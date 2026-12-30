"""Reconcile option and futures cash from a completed simulation."""

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
import json
import sys


@dataclass
class Ledger:
    """Rebuild positions, fees and net cash without simulator totals."""

    positions: Counter = field(default_factory=Counter)
    cash: Decimal = Decimal(0)
    fees: Decimal = Decimal(0)
    last_time: int = -1

    def apply(self, trade):
        """Book one signed transaction in event order."""
        leg, reason = trade["leg"], trade["why"]
        qty, price = trade["qty"], Decimal(str(trade["px"]))
        name = leg, trade["id"]
        if trade["time"] < self.last_time:
            raise ValueError("Out-of-order transaction")
        if not price.is_finite() or price < 0 or type(qty) is not int or not qty:
            raise ValueError("Invalid price or quantity")
        if leg == "XSP" and reason in ("maker", "settlement"):
            multiplier = 100
            fee = Decimal("0.50" if reason == "settlement" else "0.15")
            if reason == "maker" and abs(qty) != 1:
                raise ValueError("Expected a single contract")
            if reason == "settlement" and self.positions[name] != -qty:
                raise ValueError("Settlement must flatten the series")
        elif leg == "MES" and reason in ("fill", "grid", "preExit", "close", "retry"):
            multiplier = 5
            fee = Decimal("0.08")
        else:
            raise ValueError("Unknown transaction")
        self.last_time = trade["time"]
        self.positions[name] += qty
        self.cash -= price * qty * multiplier
        self.fees += fee * abs(qty)

    @property
    def net(self):
        """Return realised dollars after fees when every leg is flat."""
        if any(self.positions.values()):
            raise ValueError("Unresolved position")
        return (self.cash - self.fees).quantize(Decimal("0.00000001"))

    @classmethod
    def verify(cls, result):
        book = cls()
        for trade in result["transactions"]:
            book.apply(trade)
        if (
            book.fees != Decimal(str(result["costs"]))
            or result["net"] is None
            or book.net != Decimal(str(result["net"]))
        ):
            raise ValueError("Cash or fees disagree")
        return book


if __name__ == "__main__":
    print(Ledger.verify(json.load(sys.stdin, parse_float=Decimal)).net)
