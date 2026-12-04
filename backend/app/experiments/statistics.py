"""Pure-Python statistical aggregation and paired Student's t-test helpers.

Uses exact regularized incomplete beta continued-fraction evaluation for Student's t
two-sided p-values and 95% confidence interval critical values without external
scientific dependencies.
"""

import math
import statistics

from app.schemas.experiments import (
    MetricDistributionSchema,
    PairedComparisonStatSchema,
)


def _betacf(a: float, b: float, x: float) -> float:
    """Evaluate continued fraction for regularized incomplete beta I_x(a, b)."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30

    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d

    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c

        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    """Compute I_x(a, b) for 0 <= x <= 1."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_p_value(t_stat: float, df: int) -> float:
    """Return exact two-sided Student's t p-value using regularized incomplete beta."""
    if df < 1:
        return 1.0
    if not math.isfinite(t_stat):
        return 0.0
    x = df / (df + (t_stat * t_stat))
    p = regularized_incomplete_beta(df / 2.0, 0.5, x)
    return max(0.0, min(1.0, p))


def t_critical_95(df: int) -> float:
    """Compute exact two-sided 95% Student's t critical value t_{0.975, df}."""
    if df < 1:
        return 0.0
    low = 1.5
    high = 15.0 if df >= 2 else 20.0
    for _ in range(64):
        mid = 0.5 * (low + high)
        if student_t_two_sided_p_value(mid, df) > 0.05:
            low = mid
        else:
            high = mid
    return 0.5 * (low + high)


def compute_distribution_stats(
    metric_name: str,
    unit: str,
    raw_values: list[float | None],
) -> MetricDistributionSchema:
    """Compute mean, sample SD, median, min, max, and 95% t-CI where valid."""
    values = [float(v) for v in raw_values if v is not None]
    n = len(values)
    if n == 0:
        return MetricDistributionSchema(
            metric_name=metric_name,
            unit=unit,
            n=0,
            ci_applicable=False,
            ci_note="Metric not defined in this scenario (n = 0; denominator is 0).",
        )

    mean_val = statistics.fmean(values)
    median_val = statistics.median(values)
    min_val = min(values)
    max_val = max(values)

    if n == 1:
        return MetricDistributionSchema(
            metric_name=metric_name,
            unit=unit,
            n=1,
            mean=round(mean_val, 6),
            std=0.0,
            median=round(median_val, 6),
            minimum=round(min_val, 6),
            maximum=round(max_val, 6),
            ci_applicable=False,
            ci_note="95% CI requires n >= 2 independent/paired repetitions.",
        )

    std_val = statistics.stdev(values)
    if std_val == 0.0:
        return MetricDistributionSchema(
            metric_name=metric_name,
            unit=unit,
            n=n,
            mean=round(mean_val, 6),
            std=0.0,
            median=round(median_val, 6),
            minimum=round(min_val, 6),
            maximum=round(max_val, 6),
            ci_95_lower=round(mean_val, 6),
            ci_95_upper=round(mean_val, 6),
            ci_applicable=False,
            ci_note="Zero sample variance across repetitions (degenerate CI width = 0).",
        )

    half_width = t_critical_95(n - 1) * (std_val / math.sqrt(n))
    return MetricDistributionSchema(
        metric_name=metric_name,
        unit=unit,
        n=n,
        mean=round(mean_val, 6),
        std=round(std_val, 6),
        median=round(median_val, 6),
        minimum=round(min_val, 6),
        maximum=round(max_val, 6),
        ci_95_lower=round(mean_val - half_width, 6),
        ci_95_upper=round(mean_val + half_width, 6),
        ci_applicable=True,
        ci_note=f"Student t-interval (df={n - 1}, alpha=0.05).",
    )


def compute_paired_comparison(
    metric_name: str,
    label: str,
    unit: str,
    unguarded_raw: list[float | None],
    governed_raw: list[float | None],
) -> PairedComparisonStatSchema:
    """Compute distribution summaries plus paired two-sided Student's t-test."""
    u_dist = compute_distribution_stats(metric_name, unit, unguarded_raw)
    g_dist = compute_distribution_stats(metric_name, unit, governed_raw)

    paired_diffs = [
        float(g) - float(u)
        for u, g in zip(unguarded_raw, governed_raw)
        if u is not None and g is not None
    ]
    n_pairs = len(paired_diffs)
    if n_pairs == 0:
        return PairedComparisonStatSchema(
            metric_name=metric_name,
            label=label,
            unit=unit,
            unguarded=u_dist,
            governed=g_dist,
            test_note="Paired test not applicable (missing values in one or both arms).",
        )

    mean_diff = statistics.fmean(paired_diffs)
    if n_pairs < 2:
        return PairedComparisonStatSchema(
            metric_name=metric_name,
            label=label,
            unit=unit,
            unguarded=u_dist,
            governed=g_dist,
            mean_difference=round(mean_diff, 6),
            significant_at_05=None,
            test_note="Paired t-test requires at least 2 paired repetitions.",
        )

    sd_diff = statistics.stdev(paired_diffs)
    df = n_pairs - 1
    if sd_diff < 1e-12:
        note = (
            "Zero variance across paired differences (arms identical across all seeds)."
            if abs(mean_diff) < 1e-12
            else "Constant non-zero difference with zero across-seed variance; parametric t-test skipped."
        )
        return PairedComparisonStatSchema(
            metric_name=metric_name,
            label=label,
            unit=unit,
            unguarded=u_dist,
            governed=g_dist,
            mean_difference=round(mean_diff, 6),
            degrees_of_freedom=df,
            significant_at_05=None,
            test_note=note,
        )

    se_diff = sd_diff / math.sqrt(n_pairs)
    t_stat = mean_diff / se_diff
    p_val = student_t_two_sided_p_value(t_stat, df)
    return PairedComparisonStatSchema(
        metric_name=metric_name,
        label=label,
        unit=unit,
        unguarded=u_dist,
        governed=g_dist,
        mean_difference=round(mean_diff, 6),
        t_statistic=round(t_stat, 6),
        degrees_of_freedom=df,
        p_value=round(p_val, 8),
        significant_at_05=p_val < 0.05,
        test_note=f"Two-sided paired t-test (df={df}).",
    )
