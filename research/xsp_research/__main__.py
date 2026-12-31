"""Run a synthetic example or summarise one user-supplied execution panel."""
import argparse
import csv
import json

from .pricing import Option, microprice
from .replay import Controls, Replay
from .statistics import Panel


def example():
    option = Option(120, .20, .018)
    anchors = [(k, Option(k, .20, .018).mark(121, v).price)
               for k, v in [(115, .31), (125, .23)]]
    vol = option.interpolate(121, *anchors)
    mark = option.mark(121, vol)
    desk = Replay(Controls(limit=4, submit_delay=3, cancel_delay=7,
                           maker_fee=6, future_fee=9, expiry_fee=25))
    bid = round(mark.price*100)-3
    desk.quote(0, 1, bid, ahead=2)
    desk.trade(4, 1, bid, 2, 2*bid+4)
    desk.cancel(5, 1)
    desk.trade(7, 1, bid, 1, 2*bid+4)
    desk.hedge(10, desk.target(mark.delta), 4840, 4841, 3, 4)
    desk.quote(14, -1, bid+8, ahead=0)
    desk.trade(18, -1, bid+8, 1, 2*bid+13)
    desk.hedge(23, 0, 4841, 4842, 3, 4)
    return dict(synthetic=True, vol=vol, forward_delta=mark.delta,
                weighted_midpoint=microprice(1210, 1210.25, 7, 3),
                net_cents=desk.finish(24, 0), fills=sum(f.leg == 'option' for f in desk.flows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--csv', help='One complete date,draw,net,segment panel')
    parser.add_argument('--lag', type=int, default=1)
    args = parser.parse_args()
    if args.csv:
        with open(args.csv, encoding='utf-8-sig', newline='') as f:
            report = Panel.from_rows(csv.DictReader(f)).summary(args.lag)
    else:
        report = example()
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
