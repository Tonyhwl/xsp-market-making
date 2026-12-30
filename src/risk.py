from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True, slots=True)
class Exposure:
    delta: float = 0
    gamma: float = 0
    vega: float = 0
    weight: float = 0

    @classmethod
    def option(cls, mark, n):
        return cls(2 * n * mark.delta, 100 * n * mark.gamma, n * mark.vega, n * mark.weight)

    def __add__(self, other):
        return Exposure(
            self.delta + other.delta,
            self.gamma + other.gamma,
            self.vega + other.vega,
            self.weight + other.weight,
        )

    def shock(self, futures):
        return 50 * abs(self.delta + futures) + abs(self.gamma) / 2 + abs(self.vega)

    def project(self, x, y, z):
        return 50 * x * self.delta + y * self.gamma / 2 + z * self.vega


def breaches(book, pending, trade, low, high):
    lo = book.weight + sum(min(0, p.weight) for p in pending)
    hi = book.weight + sum(max(0, p.weight) for p in pending)
    gamma = max(hi + trade.weight, -lo - trade.weight) > max(1, hi, -lo) + 1e-10
    before = after = 0
    # Eight signed projections cover all fill subsets and hedge endpoints.
    for signs in product((-1, 1), repeat=3):
        x = signs[0]
        value = book.project(*signs) + 50 * x * (high if x > 0 else low)
        value += sum(max(0, p.project(*signs)) for p in pending)
        before = max(before, value)
        after = max(after, value + trade.project(*signs))
    return gamma, after > max(100, before) + 1e-9
