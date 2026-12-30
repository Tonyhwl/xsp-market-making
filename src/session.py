from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite
from statistics import median

from .hedging import START, STOP, LAG, SECOND, STEP
from .pricing import Smile, YEAR, black76


@dataclass(frozen=True, slots=True)
class Quoting:
    entry_edge: float
    gamma_skew: float
    hedge_penalty: float

    @classmethod
    def parse(cls, settings):
        values = [settings.get(k) for k in ("entryEdge", "gammaSkew", "hedgePenalty")]
        if any(type(x) not in (float, int) or not isfinite(x) or x < 0 for x in values):
            raise ValueError("Invalid quoting inputs")
        return cls(*values)


def previous(rows, t, age):
    i = bisect_left(rows, t, key=lambda row: row["at"])
    if i and t - rows[i - 1]["at"] <= age:
        return rows[i - 1]


class Session:
    def __init__(self, data):
        self.quoting = Quoting.parse(data.get("quoting", {}))
        self.day = data["day"]
        self.settlement = data["settlement"]
        self.contracts = {c["id"]: c for c in data["contracts"]}
        if (
            not self.contracts
            or len(self.contracts) != len(data["contracts"])
            or not isfinite(self.settlement)
            or self.settlement <= 0
        ):
            raise ValueError("Invalid contracts or settlement")
        self.depth = []
        for q in data["depth"]:
            if (
                (self.depth and q["at"] < self.depth[-1]["at"])
                or not 0 < q["bid"] < q["ask"]
                or any(type(q[k]) is not int or q[k] < 0 for k in ("bs", "as"))
            ):
                raise ValueError("Invalid MES depth")
            self.depth.append(dict(q, mid=(q["bid"] + q["ask"]) / 2))
        self.events = data["events"]
        self.quotes = defaultdict(list)
        last = START
        for e in self.events:
            if (
                type(e["t"]) is not int
                or not last <= e["t"] < STOP
                or e["kind"] not in (-1, 0, 1, 2, 3)
                or e["id"] not in self.contracts
            ):
                raise ValueError("Invalid or reversed event")
            last = e["t"]
            if e["kind"] <= 0:
                self.quotes[e["id"]].append(dict(e, at=last))
            elif e["kind"] >= 2 and (type(e["size"]) is not int or e["size"] < 1):
                raise ValueError("Invalid print")
        self.grids = {}
        self.fits = defaultdict(dict)
        self.errors = defaultdict(dict)
        for snap in data["snapshots"]:
            self.calibrate(snap)
        self.index = {i: list(self.fits[i]) for i in self.contracts}

    def mes(self, t):
        return previous(self.depth, t, SECOND)

    def seen(self, t):
        return self.mes(t - LAG)

    def calibrate(self, snap):
        j = snap["grid"]
        if (
            type(j) is not int
            or not max(self.grids, default=0) < j < 780
            or not snap["rms"] > 0
        ):
            raise ValueError("Invalid calibration grid")
        q = self.seen(j * STEP)
        if not q:
            raise ValueError("Stale futures anchor")
        self.grids[j] = dict(snap, base=q["mid"])
        fits = Smile.fit(snap["chain"], j * 30)
        rows = {r["k"]: r for r in snap["chain"] if r["dte"] == 0}
        for i, c in self.contracts.items():
            k = c["k"]
            if (0, k) not in fits:
                continue
            f, vol = self.fits[i][j] = fits[0, k]
            leg = rows[k].get("put" if c["put"] else "call")
            if leg and leg["bid"] + leg["ask"]:
                fair = black76(f, k, (23400 - j * 30) / YEAR, vol, c["put"]).fair
                self.errors[i][j] = fair - (leg["bid"] + leg["ask"]) / 2

    def residual(self, i, j):
        errors = [self.errors[i][k] for k in range(max(1, j - 10), j) if k in self.errors[i]]
        return median(errors) if len(errors) >= 3 else 0

    def mark(self, i, t, q):
        j = t // STEP
        n = bisect_right(self.index[i], j)
        if not n or not q:
            return None
        a = self.index[i][n - 1]
        f, vol = self.fits[i][a]
        if a != j and self.grids.get(j, {}).get("riskForward"):
            f = self.grids[j]["riskForward"]
            a = j
        f += (q["mid"] - self.grids[a]["base"]) / 10
        c = self.contracts[i]
        return (
            black76(f, c["k"], (23400 - t / SECOND) / YEAR, vol, c["put"]) if f > 0 else None
        )
