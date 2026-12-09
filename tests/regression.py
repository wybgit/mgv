"""Run the fast suite and optionally enable companion system checks."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="build the frontend and test Chromium")
    parser.add_argument("--docker", action="store_true", help="run the MindCmd regressions and both Harness target smoke tests")
    parser.add_argument("--live-llm", action="store_true", help="call the configured LLM in an isolated task")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    enabled = {"MGV_E2E_BROWSER": args.browser, "MGV_E2E_DOCKER": args.docker,
               "MGV_E2E_LLM": args.live_llm}
    env = {**os.environ, **{key: "1" for key, active in enabled.items() if active}}
    for key, active in enabled.items():
        if not active:
            env.pop(key, None)
    if args.browser:
        npm = shutil.which("npm")
        if not npm:
            parser.error("--browser requires npm")
        if not (root / "web/node_modules").is_dir():
            subprocess.run([npm, "ci"], cwd=root / "web", check=True)
        with TemporaryDirectory(prefix="mgv-browser-assets-") as out:
            subprocess.run([npm, "run", "build", "--", "--outDir", out, "--emptyOutDir"], cwd=root / "web", check=True)
            env["MGV_E2E_WEB_DIST"] = out
            return subprocess.call([sys.executable, "-m", "pytest", "-ra"], cwd=root, env=env)
    return subprocess.call([sys.executable, "-m", "pytest", "-ra"], cwd=root, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
