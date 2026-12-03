from app.core.backoff import compute_backoff_seconds


def test_backoff_bounds_scale_exponentially():
    for _ in range(50):
        # Attempt 1: raw 5s -> equal jitter range [2, 5]
        d1 = compute_backoff_seconds(attempt_number=1, base_seconds=5, max_seconds=300)
        assert 2 <= d1 <= 5

        # Attempt 2: raw 25s -> equal jitter range [12, 25]
        d2 = compute_backoff_seconds(attempt_number=2, base_seconds=5, max_seconds=300)
        assert 12 <= d2 <= 25

        # Attempt 3: raw 125s -> equal jitter range [62, 125]
        d3 = compute_backoff_seconds(attempt_number=3, base_seconds=5, max_seconds=300)
        assert 62 <= d3 <= 125


def test_backoff_respects_max_cap():
    for _ in range(30):
        delay = compute_backoff_seconds(attempt_number=10, base_seconds=5, max_seconds=300)
        assert 150 <= delay <= 300


def test_backoff_honors_numeric_retry_after():
    assert compute_backoff_seconds(1, retry_after_header="42") == 42
    # Still respects max_seconds cap
    assert compute_backoff_seconds(1, max_seconds=300, retry_after_header="9999") == 300


def test_backoff_ignores_non_numeric_retry_after():
    delay = compute_backoff_seconds(1, base_seconds=5, retry_after_header="Wed, 21 Oct 2026 07:28:00 GMT")
    assert 2 <= delay <= 5
