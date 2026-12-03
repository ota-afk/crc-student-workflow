"""Tests for the warm-up script (STU-D05-BE), with requests.get replaced: no real network."""

import importlib.util
from pathlib import Path

import pytest
import requests

# scripts/ is not a package, so load the script from its file.
_PATH = Path(__file__).resolve().parents[1] / "scripts" / "warm_up.py"
_SPEC = importlib.util.spec_from_file_location("warm_up", _PATH)
warm_up = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(warm_up)


class Answer:
    status_code = 200


def test_both_services_awake_passes(monkeypatch):
    monkeypatch.setenv("API_URL", "https://api.example")
    monkeypatch.setenv("DASHBOARD_URL", "https://dashboard.example")
    called = []
    monkeypatch.setattr(
        warm_up.requests, "get", lambda url, timeout: called.append(url) or Answer()
    )
    assert warm_up.main() == 0
    assert sorted(called) == [
        "https://api.example/health",
        "https://dashboard.example/_stcore/health",
    ]


def test_service_that_never_answers_fails(monkeypatch):
    def unreachable(url, timeout):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(warm_up.requests, "get", unreachable)
    monkeypatch.setattr(warm_up.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(warm_up, "WAKE_UP_SECONDS", 0.01)
    assert warm_up.wake("API", "https://api.example/health") is False


def test_missing_url_fails_loudly(monkeypatch):
    monkeypatch.setenv("API_URL", "https://api.example")
    monkeypatch.setenv("DASHBOARD_URL", "")
    assert warm_up.main() == 1


class Clock:
    """A fake clock: sleep() moves time forward instantly, so the test takes no time."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def test_keep_alive_pings_both_services_every_ten_minutes(monkeypatch):
    monkeypatch.setenv("API_URL", "https://api.example")
    monkeypatch.setenv("DASHBOARD_URL", "https://dashboard.example")
    clock = Clock()
    monkeypatch.setattr(warm_up.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(warm_up.time, "sleep", clock.sleep)
    called = []
    monkeypatch.setattr(
        warm_up.requests, "get", lambda url, timeout: called.append(url) or Answer()
    )
    assert warm_up.main(["--keep-alive", "25"]) == 0
    # Woken once, then pinged at 10, 20 and 25 minutes: never 15 idle minutes in a row.
    assert clock.sleeps == [600, 600, 300]
    assert all(seconds < 15 * 60 for seconds in clock.sleeps)
    assert called.count("https://api.example/health") == 4
    assert called.count("https://dashboard.example/_stcore/health") == 4


def test_keep_alive_reports_a_round_that_failed(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(warm_up.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(warm_up.time, "sleep", clock.sleep)
    monkeypatch.setattr(warm_up, "WAKE_UP_SECONDS", 1)
    answers = iter([Answer(), requests.ConnectionError("asleep"), Answer()])

    def flaky(url, timeout):
        answer = next(answers, Answer())
        if isinstance(answer, Exception):
            clock.now += 2  # the failed round used up its wake-up time
            raise answer
        return answer

    monkeypatch.setattr(warm_up.requests, "get", flaky)
    checks = [("API", "https://api.example/health")]
    # Three rounds; the second fails, the third succeeds, and the result says so.
    assert warm_up.keep_alive(checks, 30 * 60) is False


def test_no_keep_alive_wakes_once_and_stops(monkeypatch):
    monkeypatch.setenv("API_URL", "https://api.example")
    monkeypatch.setenv("DASHBOARD_URL", "https://dashboard.example")
    clock = Clock()
    monkeypatch.setattr(warm_up.time, "sleep", clock.sleep)
    monkeypatch.setattr(warm_up.requests, "get", lambda url, timeout: Answer())
    assert warm_up.main([]) == 0
    assert clock.sleeps == []


def test_negative_keep_alive_is_refused():
    with pytest.raises(SystemExit):
        warm_up.main(["--keep-alive", "-5"])
