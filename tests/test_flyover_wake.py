"""Flyover's first load waits for a sleeping API instead of failing (P0: #89, #90, #91).

A free Render service sleeps after 15 idle minutes and takes about a minute to wake (#87),
but the dashboard used to give up after 10-15 seconds. These tests fake the API and the clock,
so nothing really sleeps and no network is used.
"""

from pathlib import Path

import requests
from streamlit.testing.v1 import AppTest
from test_live_api import Bridge

from student_workflow import flyover_client

APP = Path(__file__).resolve().parents[1] / "app/flyover_app.py"


class FakeClock:
    """Stands in for the `time` module inside flyover_client: sleeping only moves the clock."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class SleepyApi:
    """The real API in process, except /health times out `naps` times first (a cold start)."""

    def __init__(self, naps: int = 0) -> None:
        self.naps = naps
        self.health_calls = 0
        self.bridge = Bridge()

    def get(self, url, **kw):
        if url.endswith("/health"):
            self.health_calls += 1
            if self.health_calls <= self.naps:
                raise requests.Timeout("still waking up (test)")
        return self.bridge.get(url, **kw)


def asleep(monkeypatch, naps: int) -> tuple[SleepyApi, FakeClock]:
    monkeypatch.setenv("USE_MOCK", "false")
    monkeypatch.setenv("API_URL", "http://localhost:8000")  # the address Bridge strips
    api, clock = SleepyApi(naps), FakeClock()
    monkeypatch.setattr(requests, "get", api.get)
    monkeypatch.setattr(requests, "post", api.bridge.post)
    monkeypatch.setattr(flyover_client, "time", clock)
    return api, clock


# ---- wait_for_api: the client side ----


def test_wait_for_api_returns_true_once_health_answers(monkeypatch):
    api, _ = asleep(monkeypatch, naps=2)
    assert flyover_client.wait_for_api("http://localhost:8000") is True
    assert api.health_calls == 3


def test_wait_for_api_waits_longer_after_each_failed_try(monkeypatch):
    _, clock = asleep(monkeypatch, naps=5)
    flyover_client.wait_for_api("http://localhost:8000")
    assert clock.sleeps == [1, 2, 4, 8, 8]  # backoff, capped so a woken API is noticed soon


def test_wait_for_api_gives_up_after_the_wake_up_limit(monkeypatch):
    _, clock = asleep(monkeypatch, naps=10_000)  # never wakes
    assert flyover_client.wait_for_api("http://localhost:8000") is False
    assert clock.now <= flyover_client.WAKE_UP_SECONDS


# ---- the app: first visit ----


def test_first_visit_waits_for_a_sleeping_api_then_shows_sign_in(monkeypatch):
    api, _ = asleep(monkeypatch, naps=3)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    assert not app.error
    assert app.selectbox(key="flyover_signin_school").value == "crc"
    assert api.health_calls == 4


def test_the_api_is_checked_once_per_session(monkeypatch):
    api, _ = asleep(monkeypatch, naps=0)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    app.run()  # a rerun (any click) must not wait for the API again
    assert api.health_calls == 1


def test_an_api_that_never_wakes_offers_retry_and_retry_recovers(monkeypatch):
    api, _ = asleep(monkeypatch, naps=10_000)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert any("could not wake up" in error.value for error in app.error)
    api.naps = 0  # the API is up now; the failure was not kept, so Retry asks again (#91)
    app.button(key="flyover_wake_retry").click().run()
    assert not app.exception
    assert not app.error
    assert app.selectbox(key="flyover_signin_school").value == "crc"
