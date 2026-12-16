"""Small JSON process adapter for agents and service managers."""

import argparse
import json
import os
import sys

from . import diagnostics
from .application import Application
from .util import ReviewError


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Agent JSON interface for repository reviews")
    parser.add_argument("--config", required=True, help="External private JSON instance profile")
    parser.add_argument("--worker", action="store_true", help="Drain durable queued work")
    parser.add_argument(
        "--serve", action="store_true", help="Serve durable queued work until stopped"
    )
    args = parser.parse_args()
    try:
        if args.serve:
            Application(args.config).serve()
            return 0
        request = {"operation": "work"} if args.worker else json.load(sys.stdin)
        app = Application(args.config)
        with diagnostics.session(app.config.state / "diagnostics", "interface"):
            diagnostics.checkpoint("interface_request")
            response = app.request(request)
        print(json.dumps({"ok": True, "result": response}, ensure_ascii=False))
    except (ReviewError, ValueError, KeyError, TypeError, OSError) as exc:
        message = (
            str(exc) if isinstance(exc, ReviewError) else "Invalid input or unavailable resource"
        )
        print(json.dumps({"ok": False, "error": message}))
        return 1
    return 0
