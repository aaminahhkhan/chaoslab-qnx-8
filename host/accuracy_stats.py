"""Statistical summaries for ChaosLab. Timestamp units stay explicit at call sites."""

from math import ceil, comb, isfinite, log
from random import Random

from analyze import pct


def interval(values, confidence=0.95):
    ordered = sorted(values)
    alpha = (1 - confidence) / 2
    return [pct(ordered, 100 * alpha), pct(ordered, 100 * (1 - alpha))]


def quantile_ci(values, probability, *, draws=2000, seed=42):
    sample = list(values)
    if len(sample) < 2 or not all(isfinite(x) for x in sample):
        raise ValueError("At least two finite measurements are required")
    if not 0 < probability < 1 or draws < 100:
        raise ValueError("Invalid quantile or bootstrap draw count")
    n = len(sample)
    rng = Random(seed)
    estimates = [pct(sorted(rng.choices(sample, k=n)), 100 * probability) for _ in range(draws)]
    minimum = ceil(log(0.05) / log(probability))
    return {
        "n": n, "estimate": pct(sorted(sample), 100 * probability),
        "ci95": interval(estimates), "tail_minimum_n": minimum,
        "tail_sample_supported": n >= minimum, "bootstrap_draws": draws, "seed": seed,
        "method": "percentile bootstrap of trial rows, conditional on exchangeability",
    }


def zero_failure_upper(n, confidence=0.95):
    if n < 1 or not 0 < confidence < 1:
        raise ValueError("A positive trial count and confidence in (0, 1) are required")
    return 1 - (1 - confidence) ** (1 / n)


def binomial_interval(failures, n):
    """Two-sided 95% Clopper-Pearson interval for independent Bernoulli trials."""
    if not 0 <= failures <= n or n < 1:
        raise ValueError("Invalid event and trial counts")

    def invert(k, target):
        lo, hi = 0.0, 1.0
        for _ in range(55):
            trial = (lo + hi) / 2
            cdf = sum(comb(n, i) * trial**i * (1 - trial)**(n - i) for i in range(k + 1))
            if cdf > target:
                lo = trial
            else:
                hi = trial
        return (lo + hi) / 2

    return [0.0 if failures == 0 else invert(failures - 1, 0.975),
            1.0 if failures == n else invert(failures, 0.025)]


def paired_test(off, on, *, draws=2000, seed=42):
    import itertools

    if len(off) != len(on) or not 2 <= len(off) <= 16:
        raise ValueError("Provide two to sixteen complete pairs for the exact sign-flip test")
    differences = [b - a for a, b in zip(off, on)]
    if not all(isfinite(x) for x in differences):
        raise ValueError("Paired observations must be finite")
    n = len(differences)
    rng = Random(seed)
    observed = sum(differences)
    extremes = sum(abs(sum(sign * x for sign, x in zip(signs, differences)))
                   >= abs(observed) - 1e-12
                   for signs in itertools.product((-1, 1), repeat=n))
    estimates = [sum(rng.choices(differences, k=n)) / n for _ in range(draws)]
    return {"n_pairs": n, "mean_on_minus_off": observed / n, "ci95": interval(estimates),
            "p_value": extremes / (2**n),
            "method": "paired percentile bootstrap and exact two-sided sign-flip test"}
