"""Hermes no-agent script: submit once; the independent worker owns execution."""

import json
import subprocess
from pathlib import Path


def main():
    runner = Path.home() / ".local/bin/repo-review"
    result = subprocess.run(
        [str(runner)],
        input=json.dumps({"operation": "campaign"}),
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
