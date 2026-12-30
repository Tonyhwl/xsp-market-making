from itertools import groupby
from heapq import merge
from operator import itemgetter
from math import fsum

from .execution import Allocation
from .hedging import START, STOP, END, STEP
from .inventory import Inventory


class Replay:
    def __init__(self, session):
        self.session = session

    def run(self, history=None, draw=0):
        allocation = Allocation(self.session.day, history, draw)
        book = Inventory(self.session)
        sample = 0
        grid = ((t, None, None) for t in range(START, STOP, STEP))
        events = ((e["t"], row, e) for row, e in enumerate(self.session.events))
        for t, group in groupby(merge(grid, events, key=itemgetter(0)), key=itemgetter(0)):
            book.advance(t)
            review = filled = False
            for _, row, e in group:
                if e is None:
                    review = True
                    continue
                if e["kind"] <= 0:
                    book.withdraw(e["id"], t, True)
                if e["kind"] in (0, 1):
                    book.quote(e, row)
                elif e["kind"] >= 2:
                    sample += 1
                    order = allocation.match(book.orders, e, sample)
                    if order:
                        book.orders.remove(order)
                        i = order.contract
                        book.positions[i] += order.side
                        if not book.positions[i]:
                            del book.positions[i]
                        book.fills += 1
                        filled = True
                        book.transactions.append(
                            dict(
                                time=t,
                                leg="XSP",
                                id=i,
                                qty=order.side,
                                px=order.price / 100,
                                why="maker",
                            )
                        )
            if review or filled:
                book.sample(t, filled)
        return self.finish(book)

    def finish(self, book):
        book.advance(STOP)
        book.orders.clear()
        book.hedge.close()
        for i, n in book.positions.items():
            c = self.session.contracts[i]
            intrinsic = (self.session.settlement - c["k"]) * (-1 if c["put"] else 1)
            book.transactions.append(
                dict(time=END, leg="XSP", id=i, qty=-n, px=max(0, intrinsic), why="settlement")
            )
        settled = sum(map(abs, book.positions.values()))
        sides = sum(abs(x["qty"]) for x in book.transactions if x["leg"] == "MES")
        fees = round(0.15 * book.fills + 0.5 * settled + 0.08 * sides, 8)
        cash = fsum(
            -x["qty"] * x["px"] * (100 if x["leg"] == "XSP" else 5) for x in book.transactions
        )
        return dict(
            transactions=book.transactions,
            costs=fees,
            fills=book.fills,
            settled=settled,
            unresolved=abs(book.hedge.position),
            path=book.path,
            peak_reserved=book.peak_reserved,
            net=None if book.hedge.position else round(cash - fees, 8),
        )
