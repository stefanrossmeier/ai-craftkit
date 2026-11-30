"""Hermes no-agent script: submit once; the independent worker owns execution."""

import argparse
import json
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository")
    parser.add_argument("--timezone", default="Europe/Berlin")
    args = parser.parse_args()
    runner = Path.home() / ".local/bin/repo-review"
    day = datetime.now(ZoneInfo(args.timezone)).date().isoformat()
    request = {"operation": "campaign", "trigger_id": "nightly:" + day}
    if args.repository:
        request = {
            "operation": "submit",
            "repository": args.repository,
            "trigger_id": "nightly:" + day,
        }
    result = subprocess.run(
        [str(runner)],
        input=json.dumps(request),
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    try:
        response = json.loads(result.stdout)
    except ValueError:
        print(json.dumps({"ok": False, "error": "Review trigger did not return JSON"}))
        return 1
    print(json.dumps(response))
    return 0 if result.returncode == 0 and response.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
