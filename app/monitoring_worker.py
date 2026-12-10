"""Run `python -m app.monitoring_worker --once` from a server-side scheduler.

Without --once, a continuously running worker checks due trackers every minute.
The same database lock and checkpoints are shared with the HTTP scheduler.
"""
import argparse
import json
import signal
import threading
from app.services.monitor_service import run_due


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    while not stop.is_set():
        try:
            result = run_due()
            print(json.dumps(result), flush=True)
        except Exception:
            print(json.dumps({'status': 'error', 'message': 'Database or scheduler unavailable; retrying'}), flush=True)
            if args.once:
                raise SystemExit(1) from None
        if args.once:
            return
        stop.wait(60)


if __name__ == '__main__':
    main()
