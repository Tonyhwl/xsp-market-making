from dataclasses import dataclass
from datetime import date
from math import inf, isfinite

DELAY = 1_000_000
MASK = 0xFFFFFFFF


def uniform(day, draw, event, channel):
    v = (
        (day + 1) * 0x9E3779B1
        ^ (draw + 1) * 0x85EBCA77
        ^ (event + 1) * 0xC2B2AE3D
        ^ channel * 0x27D4EB2D
    ) & MASK
    v = ((v ^ (v >> 16)) * 0x7FEB352D) & MASK
    v = ((v ^ (v >> 15)) * 0x846CA68B) & MASK
    return (v ^ (v >> 16)) / 2**32


@dataclass(eq=False, slots=True)
class Order:
    contract: int
    side: int
    price: int
    venue: int
    origin: int
    arrival: int
    cancel: float = inf
    retired: bool = False
    ahead: int = 0
    improves: bool = False
    invalid: bool = False

    def withdraw(self, t, reset=False):
        self.retired |= reset
        self.cancel = min(self.cancel, t + DELAY)

    def check_arrival(self, quote, event):
        if not quote:
            self.invalid = True
            return
        key = "b" if self.side > 0 else "a"
        better = self.side * (self.price - quote[key])
        if not better and quote.get(key + "p") == event[key + "p"]:
            self.ahead = quote.get(key + "s", 0)
        crossed = self.price >= quote["a"] if self.side > 0 else self.price <= quote["b"]
        self.invalid = (
            not quote["b"]
            or not quote["a"]
            or crossed
            or better < 0
            or (better == 0 and not self.ahead)
        )
        self.improves = not self.invalid and better > 0


class Allocation:
    def __init__(self, day, history, draw):
        self.day = date.fromisoformat(day).day
        self.draw = draw
        self.table = None
        if history is None:
            return
        previous = history.get("previous")
        if not previous or any(
            date.fromisoformat(d) >= date.fromisoformat(day) for d in previous
        ):
            raise ValueError("Use earlier calibration dates")
        self.table = history.get("table") or {}
        for key in ("bid", "ask"):
            if not self.table.get(key):
                raise ValueError("Missing allocation curve")
            last = -1
            for age, p in self.table[key]:
                if type(age) is not int or age <= last or not isfinite(p) or not 0 <= p <= 1:
                    raise ValueError("Invalid allocation curve")
                last = age

    def match(self, orders, event, sample):
        t, price, b, a = (event[k] for k in ("t", "price", "b", "a"))
        if not b <= price <= a or 2 * price == a + b:
            return None
        side = 1 if 2 * price < a + b else -1
        for order in orders:
            if (
                order.invalid
                or order.contract != event["id"]
                or order.side != side
                or order.venue != event["venue"]
                or not order.arrival < t < order.cancel
                or (event["kind"] == 3 and order.cancel == inf)
            ):
                continue
            limit = order.price
            if not self.table or not order.improves:
                if price != limit:
                    continue
                if order.ahead >= event["size"]:
                    order.ahead -= event["size"]
                    return None
                return order
            if limit != price and (
                side * (limit - price) <= 0
                or not b < limit < a
                or side * (a + b - 2 * limit) <= 0
            ):
                continue
            curve = self.table["bid" if side > 0 else "ask"]
            p = next((v for age, v in curve if t - order.arrival <= age), 0)
            if (
                uniform(self.day, self.draw, order.origin, 1 if side > 0 else 2) < p
                and uniform(self.day, self.draw, sample, 3) < 0.5
            ):
                return order
            return None
        return None
