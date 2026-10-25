from catcash.bot.ratelimit import RateLimiter, Verdict


def test_rate_limiter_window():
    limiter = RateLimiter(max_messages=2, window_seconds=60)
    assert [limiter.check(1, now=t) for t in (0, 1, 2, 3)] == [
        Verdict.ALLOW, Verdict.ALLOW, Verdict.WARN, Verdict.DROP,
    ]  # fmt: skip
    assert limiter.check(2, now=3) is Verdict.ALLOW  # у другого человека свой счётчик
    assert limiter.check(1, now=60.5) is Verdict.ALLOW  # первое сообщение вышло из окна
    assert limiter.check(1, now=61.5) is Verdict.ALLOW
    assert limiter.check(1, now=62) is Verdict.WARN  # новое окно — снова одно предупреждение
    assert RateLimiter(0, 60).check(1, now=0) is Verdict.ALLOW  # 0 — без лимита
