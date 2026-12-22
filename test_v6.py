from engine import Report
from profiles import resolve, validate
from day_view import trips
import unittest, tempfile, json
from pathlib import Path

P = dict(agency="City", garage="1", version="1", start="", end="", fares=["KEY 2"])


class Checks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.g = Path(folder.name) / "g.csv"
        self.d = Path(folder.name) / "d.csv"
        self.r = Report()
        self.addCleanup(self.r.close)
        self.g.write_text(
            "Location,Transaction Time,Bus Number,Route,Run,Trip,Key/TTP,Ridership\n1,2026-11-01 10:00:00,31,21,15,6,Key TWO,1\n1,2026-11-01 12:00:00,31,21,15,6,TTP 5,1\n"
        )
        self.d.write_text(
            "Location,Transaction_Types,date_time,bus,Route,Run,Trip,Keys,TTP\n1,119,11/01/2026 09:00:00,31,21,15,6,2,\n1,119,11/01/2026 10:00:00,31,21,15,6,2,\n1,143,11/01/2026 12:00:00,31,21,15,6,,5\n1,119,11/01/2026 12:00:00,31,21,15,6,2,\n"
        )

    def test_history(self):
        a = dict(P, start="2026-10-01")
        b = dict(P, start="2026-11-01 12:00", version="2", fares=["TTP 5"])
        self.r.build([self.g], [self.d], validate(json.loads(json.dumps([b, a]))))
        self.assertEqual(
            self.r.db.execute(
                "select version,fare from results where covered and src='GDS' order by ts"
            ).fetchall(),
            [("1", "KEY 2"), ("2", "TTP 5")],
        )
        self.assertEqual(trips(self.r, "covered").iloc[0].GDS, 2)
        self.r.reanalyze(["TTP 5"])
        self.assertEqual(trips(self.r, "covered").iloc[0].GDS, 1)
        self.r.reanalyze([])
        self.assertEqual(trips(self.r, "covered").iloc[0].GDS, 2)

    def test_missing(self):
        with self.assertRaisesRegex(ValueError, "coverage"):
            self.r.build([self.g], [self.d], [dict(P, start="2026-11-01 11:00")])

    def test_overlap(self):
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            resolve(
                [
                    dict(P, start="2026-10-01", end="2026-12-01"),
                    dict(P, start="2026-11-01"),
                ],
                ["1"],
                [],
            )

    def test_unknown(self):
        with self.assertRaises(ValueError):
            resolve([P, P], ["1"], [])

    def test_duplicate(self):
        self.r.build([self.g, self.g], [self.d], [P], full=True)
        self.assertEqual(self.r.duplicates, 2)
        self.assertEqual(self.r.total_gfl, 2)

    def test_shifts(self):
        for i in range(3):
            with self.g.open("a") as f:
                f.write(f"1,2026-11-01 10:15:0{i},34,21,15,6,Key TWO,1\n")
            with self.d.open("a") as f:
                f.write(f"1,119,11/02/2026 10:15:0{i},34,21,15,6,2,\n")
        self.r.build([self.g], [self.d], [P])
        self.assertEqual(len(self.r.frame("from shifts")), 3)


if __name__ == "__main__":
    unittest.main()
