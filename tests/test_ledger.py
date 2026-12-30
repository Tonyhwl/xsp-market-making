"""Independent checks of the example and settlement ledger."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

from ledger import Ledger


class LedgerTests(unittest.TestCase):
    def test_example(self):
        script = Path(__file__).resolve().parents[1] / "example.py"
        data = json.loads(subprocess.check_output([sys.executable, script]))
        self.assertEqual(str(Ledger.verify(data).net), "3.29000000")
        data["costs"] = 0
        with self.assertRaises(ValueError):
            Ledger.verify(data)

    def test_unsettled_inventory(self):
        ledger = Ledger()
        entry = dict(time=1, id=3, qty=-1, px=1.25, leg="XSP", why="maker")
        ledger.apply(entry)
        with self.assertRaises(ValueError):
            _ = ledger.net
        ledger.apply(dict(entry, time=2, qty=1, px=0.75, why="settlement"))
        self.assertEqual(str(ledger.net), "49.35000000")
        with self.assertRaises(ValueError):
            ledger.apply(entry)

    def test_unresolved_hedge(self):
        book = Ledger()
        book.apply(dict(time=1, id="MES", qty=-1, px=3000, leg="MES", why="grid"))
        with self.assertRaises(ValueError):
            _ = book.net
