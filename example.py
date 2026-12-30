import json

from src.hedging import START, END, SECOND
from src.pricing import black76, YEAR
from src.replay import Replay
from src.session import Session


def synthetic():
    def leg(k, put):
        fair = black76(99.95, k, 21600 / YEAR, 0.35, put).fair
        return dict(bid=fair - 0.001, ask=fair + 0.001)

    chain = [dict(k=k, dte=0, put=leg(k, True), call=leg(k, False)) for k in range(98, 103)]
    quote = dict(id=1, b=30, a=38, bp=22, ap=22, bs=2, kind=0, recent=True)
    quote["as"] = 2
    trade = dict(id=1, b=30, a=38, venue=22, size=1, kind=2)
    depth = [
        {"at": t, "bid": 999.5, "ask": 999.75, "bs": 4, "as": 4}
        for t in range(START - SECOND, END + 1, SECOND)
    ]
    return dict(
        day="2030-01-07",
        settlement=100.15,
        quoting=dict(entryEdge=0.25, gammaSkew=0.75, hedgePenalty=1.25),
        contracts=[dict(id=1, k=100, put=False)],
        snapshots=[dict(grid=60, rms=1, chain=chain)],
        depth=depth,
        events=[
            dict(quote, t=START + 1_000_000),
            dict(trade, t=START + 3_000_000, price=31),
            dict(quote, t=START + 30_000_000),
            dict(quote, t=START + 32_000_000, kind=1),
            dict(trade, t=START + 35_000_000, price=36),
        ],
    )


if __name__ == "__main__":
    result = Replay(Session(synthetic())).run()
    print(json.dumps({k: result[k] for k in ("transactions", "costs", "net")}))
