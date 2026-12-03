"""Wake both live services before recording or judging (STU-D05-BE).

A free Render service sleeps after 15 idle minutes, and the first request then takes about a
minute. Run this a few minutes before the demo so judges never see that wait.

    uv run --env-file .env.smoke python scripts/warm_up.py

To keep them awake through the whole demo, add --keep-alive and how many minutes (W1). It wakes
both, then asks each health page again every 10 minutes, inside the 15-minute sleep timer:

    uv run --env-file .env.smoke python scripts/warm_up.py --keep-alive 90

.env.smoke (git-ignored, see docs/deploy.md) needs API_URL and DASHBOARD_URL. Only the public
health pages are called, so no API key is needed.
"""

import argparse
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

logger = logging.getLogger("warm_up")

WAKE_UP_SECONDS = 180  # generous: a free service usually needs about a minute
TIMEOUT_SECONDS = 30  # per request, so a hung service doesn't stall the loop forever
PING_INTERVAL_SECONDS = 10 * 60  # a free service sleeps after 15 idle minutes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wake both live services.")
    parser.add_argument(
        "--keep-alive",
        type=float,
        default=0,
        metavar="MINUTES",
        help="after waking, ping both every 10 minutes for this long",
    )
    args = parser.parse_args([] if argv is None else argv)
    if args.keep_alive < 0:
        parser.error("--keep-alive must be 0 or more minutes")
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(message)s")
    targets = {
        "API": (os.getenv("API_URL", ""), "/health"),
        "Dashboard": (os.getenv("DASHBOARD_URL", ""), "/_stcore/health"),
    }
    missing = [name for name, (url, _path) in targets.items() if not url.strip()]
    if missing:
        # Fail loudly: warming "nothing" would look like success right before the demo.
        logger.error(
            "FAIL: set API_URL and DASHBOARD_URL (missing: %s)", ", ".join(missing)
        )
        return 1
    checks = [
        (name, url.strip().rstrip("/") + path) for name, (url, path) in targets.items()
    ]
    if not wake_all(checks):
        return 1
    if args.keep_alive:
        return 0 if keep_alive(checks, args.keep_alive * 60) else 1
    return 0


def wake_all(checks: list[tuple[str, str]]) -> bool:
    # Both at once (one thread each), so the dashboard doesn't wait for the API to wake first.
    with ThreadPoolExecutor(max_workers=len(checks)) as pool:
        return all(pool.map(lambda check: wake(*check), checks))


def keep_alive(checks: list[tuple[str, str]], seconds: float) -> bool:
    """Ping every PING_INTERVAL_SECONDS until `seconds` have passed.

    A ping that fails is not the end: wake() keeps asking for up to WAKE_UP_SECONDS, so a
    service that fell asleep anyway is woken again. The result is False if any round failed,
    so the log's last line says whether the services stayed up the whole time.
    """
    deadline = time.monotonic() + seconds
    healthy = True
    while (left := deadline - time.monotonic()) > 0:
        time.sleep(min(PING_INTERVAL_SECONDS, left))
        healthy = wake_all(checks) and healthy
    logger.info("done: kept awake for %.0f minutes", seconds / 60)
    return healthy


def wake(name: str, url: str) -> bool:
    """Ask until the service answers 200, or give up after WAKE_UP_SECONDS."""
    started = time.monotonic()
    while time.monotonic() - started < WAKE_UP_SECONDS:
        try:
            if requests.get(url, timeout=TIMEOUT_SECONDS).status_code == 200:
                logger.info(
                    "ok  %s is awake (%.0f s)", name, time.monotonic() - started
                )
                return True
        except requests.RequestException:
            pass  # still waking up: try again
        time.sleep(3)
    logger.error(
        "FAIL: %s did not answer within %d seconds: %s", name, WAKE_UP_SECONDS, url
    )
    return False


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
