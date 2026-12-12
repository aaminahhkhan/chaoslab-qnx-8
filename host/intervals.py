"""One-sided Clopper-Pearson bounds (exact binomial, no external dependency)."""
import math


def _cdf(k, n, p):
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def _check(k, n):
    if n < 1 or not 0 <= k <= n:
        raise ValueError("invalid counts")


def cp_upper(failures, n, confidence=0.95):
    """One-sided Clopper-Pearson upper bound on the failure probability."""
    _check(failures, n)
    if failures == n:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _cdf(failures, n, mid) > 1 - confidence else (lo, mid)
    return (lo + hi) / 2


def cp_lower(failures, n, confidence=0.95):
    """One-sided Clopper-Pearson lower bound."""
    _check(failures, n)
    if failures == 0:
        return 0.0
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if 1 - _cdf(failures - 1, n, mid) > 1 - confidence else (mid, hi)
    return (lo + hi) / 2
