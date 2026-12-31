#!/usr/bin/env python3
"""Eval — check-rates.py judges a rate against the live endpoint price BAND.

LLAMA-RATE-FLAP (2026-09-28): dom pins no OpenRouter provider, and the
catalog's headline price for llama-3.3-70b flipped between $0.10/$0.32 and
$0.71/$0.71 from one weekly run to the next. Checking the table against the
headline alone failed every other week whichever value the table held. The
checker now builds a [min, max] band from the model's endpoints and flags a
rate only when it sits >2x outside that band.

Pinned here, against a local fixture server (no network, runs in CI):

  (a) the flap case — table 0.71/0.71, headline 0.10/0.32, endpoints
      0.10/0.32 + 0.71/0.71 — PASSES (exit 0), and the band is printed;
  (b) a genuinely stale rate, >2x above or below the band, FAILS (exit 1)
      and names the entry;
  (c) catalog unreachable → exit 2 (offline, not stale);
  (d) endpoints call failing → falls back to the headline price (so the
      flap table vs a 0.10/0.32 headline is stale again — the old behaviour).

Runs the real script as a subprocess; SKIPS if check-rates.py isn't installed.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = PROJECT_ROOT / ".github" / "skills" / "dom-usage" / "scripts" / "check-rates.py"
MODEL = "meta-llama/llama-3.3-70b-instruct"


def _price(p_in: float, p_out: float) -> dict:
    return {"prompt": f"{p_in / 1e6:.10f}", "completion": f"{p_out / 1e6:.10f}"}


# Mutable fixture state the handler serves from.
STATE: dict = {"headline": (0.10, 0.32), "endpoints": [(0.10, 0.32), (0.71, 0.71)], "endpoints_ok": True}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep test output clean
        pass

    def _send(self, code: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/v1/models":
            self._send(200, {"data": [{"id": MODEL, "pricing": _price(*STATE["headline"])}]})
        elif self.path == f"/api/v1/models/{MODEL}/endpoints":
            if not STATE["endpoints_ok"]:
                self._send(500, {"error": "boom"})
                return
            eps = [{"provider_name": f"P{i}", "pricing": _price(*p)} for i, p in enumerate(STATE["endpoints"])]
            self._send(200, {"data": {"id": MODEL, "endpoints": eps}})
        else:
            self._send(404, {"error": "not found"})


def _agent_tools(tmp: Path, rate: tuple[float, float]) -> Path:
    p = tmp / "agent_tools.py"
    p.write_text(
        f'_OPENROUTER_ALIASES: dict[str, str] = {{\n    "llama": "{MODEL}",\n}}\n\n'
        f'_OPENROUTER_RATES: dict[str, tuple[float, float]] = {{\n    "llama-3.3-70b": {rate!r},\n}}\n',
        encoding="utf-8",
    )
    return p


def _run(at: Path, base: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
    env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost"
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--agent-tools", str(at), "--base-url", base],
        capture_output=True, text=True, timeout=60, env=env,
    )


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    if not SCRIPT.is_file():
        print(f"SKIP: {SCRIPT.relative_to(PROJECT_ROOT)} not installed")
        return 0

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/api/v1"
    issues: list[str] = []

    def case(name, rate, want_rc, want_text, **state):
        STATE.update({"headline": (0.10, 0.32), "endpoints": [(0.10, 0.32), (0.71, 0.71)], "endpoints_ok": True})
        STATE.update(state)
        with tempfile.TemporaryDirectory() as td:
            r = _run(_agent_tools(Path(td), rate), base)
        out = r.stdout + r.stderr
        ok = r.returncode == want_rc and all(t in out for t in want_text)
        print(f"  {'✓' if ok else '✗'} {name}: exit {r.returncode} (want {want_rc})")
        if not ok:
            issues.append(f"{name}: exit {r.returncode}, want {want_rc} + {want_text}\n{out}")

    try:
        # (a) the flap: headline at the cheap end, table at the dear end — inside the band
        case("flap: table 0.71 in band, headline 0.10/0.32", (0.71, 0.71), 0,
             ["✓ rate  llama-3.3-70b", "live $0.1-0.71/0.32-0.71 (2 endpoints)", "PASSED"])
        # (a') and the other half of the flap: headline at the dear end
        case("flap: table 0.71 in band, headline 0.71/0.71", (0.71, 0.71), 0,
             ["✓ rate  llama-3.3-70b", "PASSED"], headline=(0.71, 0.71))
        # (b) genuinely stale — >2x above the band's max
        case("stale: table 5.0 > 2x band max", (5.0, 5.0), 1,
             ["✗ rate  llama-3.3-70b", ">2x outside band", "FAILED"])
        # (b') genuinely stale — >2x below the band's min
        case("stale: table 0.01 < band min / 2", (0.01, 0.01), 1,
             ["✗ rate  llama-3.3-70b", "FAILED"])
        # (d) endpoints down → headline only → the flap table is stale vs 0.10/0.32
        case("endpoints 500 → headline fallback flags 0.71 vs 0.10", (0.71, 0.71), 1,
             ["headline only", "✗ rate  llama-3.3-70b"], endpoints_ok=False)
    finally:
        srv.shutdown()

    # (c) offline — nothing listening on the port
    with tempfile.TemporaryDirectory() as td:
        r = _run(_agent_tools(Path(td), (0.71, 0.71)), f"http://127.0.0.1:{_free_port()}/api/v1")
    ok = r.returncode == 2 and "cannot reach OpenRouter catalog" in r.stdout
    print(f"  {'✓' if ok else '✗'} offline: exit {r.returncode} (want 2)")
    if not ok:
        issues.append(f"offline: exit {r.returncode}\n{r.stdout}{r.stderr}")

    if issues:
        print("FAILED:\n" + "\n".join(issues))
        return 1
    print("PASSED: check-rates judges rates against the endpoint price band")
    return 0


if __name__ == "__main__":
    sys.exit(main())
