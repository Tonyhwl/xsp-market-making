from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import erfc, exp, isfinite, log, pi, sqrt
from statistics import median

YEAR = 365 * 86400
RATE = 0.04


def cdf(x):
    return erfc(-x / sqrt(2)) / 2


@dataclass(frozen=True, slots=True)
class Mark:
    fair: float
    delta: float
    gamma: float
    vega: float
    theta: float
    weight: float


def black76(f, k, years, vol, put=False, rate=RATE):
    if min(f, k, years, vol) <= 0 or not isfinite(f + k + years + vol + rate):
        raise ValueError("Invalid Black-76 inputs")
    sd = vol * sqrt(years)
    df = exp(-rate * years)
    d1 = log(f / k) / sd + sd / 2
    sign = -1 if put else 1
    delta = sign * df * cdf(sign * d1)
    fair = max(0, f * delta - sign * df * k * cdf(sign * (d1 - sd)))
    weight = exp(-d1 * d1 / 2)
    gamma = df * weight / (sqrt(2 * pi) * f * sd)
    vega = gamma * f * f * vol * years
    theta = 100 * (rate * fair - gamma * (f * vol) ** 2 / 2) / 365
    return Mark(fair, delta, gamma, vega, theta, weight)


def variance(f, k, premium, years):
    low, high = sorted((f, k))
    if not 0 < premium < low:
        return None
    root = sqrt(years)
    lo, hi, sd = 0.01 * root, 3 * root, 0.2 * root
    for _ in range(32):
        x = log(low / high) / sd + sd / 2
        error = low * cdf(x) - high * cdf(x - sd) - premium
        if abs(error) < 1e-8:
            return sd * sd
        if error > 0:
            hi = sd
        else:
            lo = sd
        slope = low * exp(-x * x / 2) / sqrt(2 * pi)
        trial = sd - error / slope if slope else lo
        sd = trial if lo < trial < hi else (lo + hi) / 2
    return None


def clean(q, dte):
    if q:
        b, a = q["bid"], q["ask"]
        cap = max(0 if dte else 0.04, (a + b) / 4)
        if 0 < b < a and a - b <= min(0.500000001, cap):
            return b, a


class Smile:
    """Fit total variance with both legs of each target strike withheld."""

    def __init__(self, rows, years, dte=0, rate=RATE):
        self.years = years
        self.df = exp(-rate * years)
        counts = Counter(r["k"] for r in rows)
        self.quotes = {}
        self.parity = {}
        for row in rows:
            k = row["k"]
            if counts[k] != 1:
                continue
            call, put = clean(row.get("call"), dte), clean(row.get("put"), dte)
            self.quotes[k] = call, put
            if call and put:
                f = k + (sum(call) - sum(put)) / (2 * self.df)
                if f > 0:
                    self.parity[k] = f

    def anchors(self, f):
        points = {}
        for k in sorted(self.quotes):
            quote = self.quotes[k][k <= f]
            if not quote or abs(self.parity.get(k, f) - f) > 0.5:
                continue
            total = variance(f, k, sum(quote) / (2 * self.df), self.years)
            if total:
                intrinsic = self.df * max(k - f, 0)
                points[k] = total, quote[0] + intrinsic, quote[1] + intrinsic
        return points

    def interpolate(self, minimum):
        groups = {}
        for k in self.quotes:
            peers = [v for strike, v in self.parity.items() if strike != k]
            if len(peers) < minimum:
                continue
            f = median(peers)
            if 2 * sum(abs(v - f) <= 0.5 for v in peers) <= len(peers):
                continue
            if f not in groups:
                points = self.anchors(f)
                groups[f] = points, list(points)
            points, keys = groups[f]
            i = bisect_left(keys, k)
            j = i + (k in points)
            if not i or j >= len(keys):
                continue
            a, b = keys[i - 1], keys[j]
            va, ba, aa = points[a]
            vb, bb, ab = points[b]
            if ba > ab + 1e-9 or bb - aa > self.df * (b - a) + 1e-9:
                continue
            w = log(k / a) / log(b / a)
            yield k, (f, sqrt(((1 - w) * va + w * vb) / self.years))

    @classmethod
    def fit(cls, chain, elapsed, rate=RATE):
        groups = defaultdict(list)
        for row in chain:
            if row["k"] > 0 and isinstance(row["dte"], int) and row["dte"] >= 0:
                groups[row["dte"]].append(row)
        fits = {}
        for dte, rows in groups.items():
            years = (86400 * dte + 23400 - elapsed) / YEAR
            if years > 0:
                smile = cls(rows, years, dte, rate)
                for k, fit in smile.interpolate(3 if dte else 2):
                    fits[dte, k] = fit
        return fits
