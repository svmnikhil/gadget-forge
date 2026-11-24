"""SW1 step 0, the part the spike does not record: what this computer's Claude Code can do.

Run on the Mac (double-click scripts/sw1_step0.command, or .venv/bin/python scripts/sw1_step0.py).
It writes data/sw1-step0.json with:
  - the `claude` version and its --help text (which flags and permission controls exist);
  - whether each model the swarm wants can be selected by flag, tried with one one-word turn each.
It uses the signed-in `claude` exactly as the viewer's runner does: API keys are removed from the
environment, no tools are allowed, and nothing is read from .env. Three one-word turns is all it spends.
"""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from forge import runner  # noqa: E402

MODELS = ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5"]
OUT = ROOT / "data" / "sw1-step0.json"


def main():
    claude = runner.claude_bin()
    if not claude:
        sys.exit("Claude Code (`claude`) was not found. Install it and run `claude` once in Terminal to sign in.")
    env = runner.clean_env()
    res = {"date": time.strftime("%Y-%m-%d %H:%M"), "claudePath": claude, "models": {}}
    res["version"] = subprocess.run([claude, "--version"], capture_output=True, text=True, env=env).stdout.strip()
    res["help"] = subprocess.run([claude, "--help"], capture_output=True, text=True, env=env).stdout
    work = Path(tempfile.mkdtemp(prefix="gf-step0-"))
    cfg = work / "mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {}}))
    for model in MODELS:
        cmd = [claude, "-p", "Reply with the single word ok.", "--model", model, "--output-format", "json",
               "--mcp-config", str(cfg), "--strict-mcp-config", "--disallowedTools", ",".join(runner.DISALLOWED)]
        t0 = time.time()
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(work), timeout=180)
            try:
                ev = json.loads(p.stdout)
                ev = ev[-1] if isinstance(ev, list) else ev
            except ValueError:
                ev = {}
            res["models"][model] = {"exit": p.returncode, "ok": p.returncode == 0 and not ev.get("is_error", True),
                                    "said": str(ev.get("result"))[:120], "answeredBy": sorted(ev.get("modelUsage") or {}),
                                    "seconds": round(time.time() - t0, 1), "costEstimateUsd": ev.get("total_cost_usd"),
                                    "stderr": p.stderr.strip()[-300:]}
        except subprocess.TimeoutExpired:
            res["models"][model] = {"ok": False, "said": "timed out after 180 s"}
        m = res["models"][model]
        print(f"  {model}: {'selectable' if m['ok'] else 'NOT selectable'} {m.get('answeredBy', '')} {m.get('said', '')[:60]}")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1))
    print(f"Claude Code {res['version']}. Written to {OUT}.")
    if not res["models"][MODELS[0]]["ok"]:
        print("Fable 5.2 could not be selected. The swarm does not substitute a model silently: SW1 stops here.")


if __name__ == "__main__":
    main()
