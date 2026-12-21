import unittest
from reported import Summary, infer
from engine import Report
from pathlib import Path

SAMPLE = b"""EVENT SUMMARY (ROUTESUM) REPORT - BY ROUTE-DATE
"DECEMBER 7, 2026 - DECEMBER 8, 2026"
Revenue and Ridership By Route
Route,Date,Ridership
10,12/07/2026,2
10,12/08/2026,3
TOTAL,,5
Key Count By Route
Route,Date,Key 1 Pass,Key 4 Bike,Key B Test
10,12/07/2026,1,4,0
10,12/08/2026,1,5,0
TOTAL,,2,9,0
Preset and Key Count with Riderships by Route
Location,Route,Key 1 Pass,Key 4 Bike,Key B Test
1 - Depot,10,2,0,0
Total,,2,0,0
Token, Ticket, and Pass Count
Location,Route,Date,TTP1 Day,TTP2 Transfer
1-Depot,10,12/07/2026,1,2
1-Depot,10,12/08/2026,2,3
Route Total,,,3,5

Location Total,,,3,5
Grand Total,,,3,5
Search Criteria:
Location:,1
Filter:,Route > 0
"""


class TestSummary(unittest.TestCase):
    def test_distinct_evidence(self):
        s = Summary(SAMPLE, "example.csv")
        self.assertEqual(s.total, 5)
        self.assertEqual(s.key_total, 2)
        self.assertEqual(s.ttp_total, 8)
        self.assertEqual(
            s.config["Legacy evidence"].tolist(),
            ["Enabled", "Disabled", "Unknown", "Inferred enabled", "Inferred disabled"],
        )

    def test_printed_mismatch(self):
        with self.assertRaises(ValueError):
            Summary(SAMPLE.replace(b"TOTAL,,5", b"TOTAL,,7"), "bad.csv")

    def test_ambiguous(self):
        self.assertEqual(infer([[1, 1]], [1])[:3], ([None, None], 0, 2))

    def test_inexact(self):
        self.assertEqual(infer([[10], [5]], [10, 4])[:3], ([1], 1, 1))

    def test_scope(self):
        r = Report()
        self.addCleanup(r.close)
        root = Path(r.temp.name)
        g = root / "g.csv"
        d = root / "d.csv"
        g.write_text(
            "Location,Transaction Time,Bus Number,Route,Key/TTP,Ridership\n1,2026-12-07 10:00:00,11,10,Key ONE,3\n1,2026-12-07 11:00:00,12,Not Set,Key ONE,9\n2,2026-12-07 10:00:00,15,10,Key ONE,22\n"
        )
        d.write_text(
            "Location,date_time,bus,Route,Keys,Transaction_Types\n1,12/07/2026 10:00:00,11,10,1,119 - Got fare\n2,12/07/2026 10:00:00,15,10,1,119 - Got fare\n"
        )
        s = Summary(SAMPLE, "test")
        r.build([g], [d], summaries=[s], full=True)
        self.assertEqual(s.removed, 9)
        self.assertEqual(s.skipped, 1)
        self.assertEqual(s.comparison.Difference.sum(), 1)
        self.assertFalse(s.gfl)
        r.reanalyze(["KEY 1"])
        self.assertEqual(s.comparison.Difference.sum(), 1)
        self.assertEqual(r.db.execute("select count(*) from results").fetchone()[0], 0)
        r.reanalyze([])
        self.assertEqual(
            r.db.execute("select count(*) from results where covered").fetchone()[0], 2
        )
        monthly = Summary(
            SAMPLE.replace(b"Route,Date,Ridership", b"Route,,Ridership"), "month"
        )
        monthly.align(r, True)
        self.assertTrue(monthly.comparison.empty)
