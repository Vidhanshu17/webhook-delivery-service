import random


def compute_backoff_seconds(
    attempt_number: int,
    base_seconds: int = 5,
    max_seconds: int = 300,
    retry_after_header: str | None = None,
) -> int:
    """
    Computes exponential backoff with equal jitter (5s -> 25s -> 125s -> 300s cap).
    Respects numeric Retry-After headers when provided by 429/503 responses.
    """
    if retry_after_header and retry_after_header.strip().isdigit():
        return min(max(1, int(retry_after_header.strip())), max_seconds)

    raw_delay = min(max_seconds, base_seconds * (5 ** max(0, attempt_number - 1)))
    half = raw_delay / 2
    jittered = half + random.uniform(0, half)
    return max(1, int(round(jittered)))
