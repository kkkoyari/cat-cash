"""Circuit breaker и latency (specs/llm-fallback.md, 5)."""

from catcash.llm.health import HealthTracker


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def tracker():
    clock = Clock()
    return HealthTracker(rate_limit_cooldown=600, server_cooldown=300, clock=clock), clock


def test_rate_limit_opens_for_cooldown():
    h, clock = tracker()
    assert h.acquire("a")
    h.record("a", "rate_limited", 10)
    assert h.get("a").state == "open" and not h.acquire("a")
    clock.now = 599.9
    assert not h.acquire("a")
    clock.now = 600
    assert h.acquire("a") and h.get("a").state == "half_open"
    assert not h.acquire("a")  # пробный вызов — только один


def test_probe_success_closes_failure_doubles():
    h, clock = tracker()
    h.record("a", "server_error", 10)
    assert h.get("a").cooldown == 300
    clock.now = 300
    assert h.acquire("a")
    h.record("a", "server_error", 10)
    assert h.get("a").cooldown == 600 and h.get("a").open_until == 900
    clock.now = 900
    assert h.acquire("a")
    h.record("a", "ok", 50)
    assert h.get("a").state == "closed" and h.get("a").cooldown == 0


def test_cooldown_capped_at_hour():
    h, clock = tracker()
    h.record("a", "rate_limited", None)
    for _ in range(5):
        clock.now = h.get("a").open_until
        assert h.acquire("a")
        h.record("a", "rate_limited", None)
    assert h.get("a").cooldown == 3600


def test_retry_after_extends_cooldown():
    h, _ = tracker()
    h.record("a", "rate_limited", None, retry_after=1200)
    assert h.get("a").open_until == 1200


def test_three_timeouts_in_row_open():
    h, _ = tracker()
    h.record("a", "timeout", 15000)
    h.record("a", "timeout", 15000)
    assert h.get("a").state == "closed"
    h.record("a", "ok", 100)  # успех сбрасывает счётчик
    h.record("a", "timeout", 15000)
    h.record("a", "timeout", 15000)
    assert h.get("a").state == "closed"
    h.record("a", "timeout", 15000)
    assert h.get("a").state == "open" and h.get("a").cooldown == 300


def test_schema_errors_do_not_open():
    h, _ = tracker()
    for _ in range(10):
        h.record("a", "schema_error", 100)
        h.record("a", "client_error", 100)
    assert h.get("a").state == "closed"


def test_latency_percentiles():
    h, _ = tracker()
    for ms in range(1, 101):
        h.record("a", "ok", ms)
    health = h.get("a")
    assert len(health.latencies) == 50  # окно — последние 50
    assert health.percentile(0.5) == 76 and health.percentile(0.95) == 98
    assert h.get("b").percentile(0.5) is None
