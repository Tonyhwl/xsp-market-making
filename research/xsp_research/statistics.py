"""Path-aware dollar P&L statistics for complete, equally weighted panels."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from math import isfinite, sqrt
from random import Random
from statistics import mean, median, variance


def ratio(mu, var):
    return sqrt(252)*mu/sqrt(var) if var > 0 else None


def long_variance(values, lag, segments):
    """Bartlett covariance estimate without crossing segment boundaries."""
    if len(values) < 2 or not 0 <= lag < len(values) or len(segments) != len(values):
        raise ValueError('Invalid lag or segment vector')
    mu = mean(values)
    u = [x-mu for x in values]
    terms = sum(v*v for v in u)
    for k in range(1, lag+1):
        cov = sum(u[i]*u[i-k] for i in range(k, len(u))
                  if all(g == segments[i] for g in segments[i-k:i]))
        terms += 2*(1-k/(lag+1))*cov
    return terms/(len(u)-1)


@dataclass(frozen=True)
class Panel:
    """Rows are dates. Columns retain the same draw label throughout."""

    days: tuple
    labels: tuple
    samples: tuple
    segments: tuple

    def __post_init__(self):
        n = len(self.days)
        if n < 2 or n != len(self.samples) or n != len(self.segments):
            raise ValueError('Need at least two complete dates')
        if self.days != tuple(sorted(set(self.days))) or not self.labels:
            raise ValueError('Unordered dates or no draws')
        if len(set(self.labels)) != len(self.labels):
            raise ValueError('Duplicate draw')
        for row in self.samples:
            if len(row) != len(self.labels) or not all(map(isfinite, row)):
                raise ValueError('Invalid daily P&L')

    @classmethod
    def from_rows(cls, records):
        rows, groups = defaultdict(dict), {}
        for r in records:
            d, key = date.fromisoformat(r['date']), int(r['draw'])
            segment = r.get('segment', '')
            if key in rows[d] or groups.setdefault(d, segment) != segment:
                raise ValueError('Duplicate path or ambiguous segment')
            rows[d][key] = float(r['net'])
        if not rows:
            raise ValueError('Empty panel')
        days = tuple(sorted(rows))
        labels = tuple(sorted(rows[days[0]]))
        if any(set(values) != set(labels) for values in rows.values()):
            raise ValueError('Missing or unexpected draw')
        return cls(days, labels, tuple(tuple(rows[d][j] for j in labels) for d in days),
                   tuple(groups[d] for d in days))

    def daily(self):
        return [mean(r) for r in self.samples]

    def summary(self, lag=1):
        days = self.daily()
        paths = list(zip(*self.samples))
        ratios = [ratio(mean(path), variance(path)) for path in paths]
        finite = [s for s in ratios if s is not None]
        v = mean(variance(p) for p in paths)
        return dict(days=len(days), draws=len(paths), total=sum(days),
                    winning_days=sum(v > 0 for v in days), daily_sd=sqrt(variance(days)),
                    typical_path_sd=sqrt(v), sharpe_on_mean=ratio(mean(days), variance(days)),
                    individual=ratios, finite_sharpes=len(finite),
                    median_sharpe=median(finite) if finite else None,
                    single_path_ratio=ratio(mean(days), v),
                    adjusted_ratio=ratio(mean(days), mean(long_variance(p, lag, self.segments)
                                                          for p in paths)))

    def paired_interval(self, other, repetitions, seed):
        """Resample complete dates within each segment for a paired mean contrast."""
        if (self.days, self.labels, self.segments) != (other.days, other.labels, other.segments):
            raise ValueError('Panels do not align')
        if repetitions < 2:
            raise ValueError('Insufficient repetitions')
        blocks = defaultdict(list)
        for g, a, b in zip(self.segments, self.daily(), other.daily()):
            blocks[g].append(a-b)
        rng = Random(seed)
        draws = sorted(sum(sum(rng.choices(block, k=len(block))) for block in blocks.values())
                       / len(self.days) for _ in range(repetitions))

        def percentile(q):
            k = q*(len(draws)-1)
            i = int(k)
            return draws[i]+(k-i)*(draws[i+1]-draws[i])

        return percentile(.025), percentile(.975)


def drawdown(day_paths):
    """Use intraday P&L relative to each day's open, carrying prior cash."""
    cash = high = worst = 0.
    for path in day_paths:
        if not path or path[0] != 0 or not all(map(isfinite, path)):
            raise ValueError('Invalid equity path')
        for mark in path:
            high = max(high, cash+mark)
            worst = max(worst, high-cash-mark)
        cash += path[-1]
    return worst
