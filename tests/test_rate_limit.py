from app.services.rate_limit import RateLimiter


def test_memory_limiter_allows_under_limit():
    limiter = RateLimiter(redis_url=None)

    results = [limiter.allow("k", limit=3, window_seconds=60) for _ in range(3)]

    assert all(results)


def test_memory_limiter_blocks_over_limit():
    limiter = RateLimiter(redis_url=None)

    for _ in range(3):
        limiter.allow("k", limit=3, window_seconds=60)

    assert limiter.allow("k", limit=3, window_seconds=60) is False
    # different key is unaffected
    assert limiter.allow("other", limit=3, window_seconds=60) is True