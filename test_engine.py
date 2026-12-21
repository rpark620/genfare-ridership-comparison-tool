import unittest, tempfile, gzip, zipfile, io
from pathlib import Path
from engine import Report, unpack


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.r = Report()
        self.addCleanup(self.r.close)
        self.root = Path(self.r.temp.name)

    def files(self, side, events, name=""):
        f = self.root / (side + name + ".csv")
        g = side == "g"
        rows = [
            (
                "Location,Transaction Time,Bus Number,Route,Run,Trip,Key/TTP,Ridership"
                if g
                else "GDS\nLocation,date_time,bus,Route,Block,Trip,Keys,Transaction_Types,Ridership"
            )
        ]
        for day, time, bus, garage in events:
            rows.append(
                f"{garage},12/{day:02}/2026 {time},{bus},10,22,4,"
                + ("Key SEVEN,1" if g else "7,119 - Got fare,1")
            )
        f.write_text("\n".join(rows) + "\n")
        return f

    def n(self, sql):
        return self.r.db.execute(sql).fetchone()[0]

    def test_auto_garage_and_restore(self):
        events = [(7, f"08:00:{i:02}", 12, "North") for i in range(15)]
        other = [(a, b, c, 1) for a, b, c, d in events]
        self.r.build([self.files("g", events)], [self.files("d", other)])
        self.assertEqual(self.r.auto_garages, [("NORTH", "1", 15, 1)])
        self.r.reanalyze(["KEY 7"])
        self.assertEqual(self.n("select count(*) from results"), 0)
        self.assertEqual(self.n("select count(*) from baseline"), 30)
        self.r.reanalyze([])
        self.assertEqual(
            self.n("select count(*) from results where status='Matched'"), 30
        )

    def test_ambiguous_garage(self):
        events = [(7, f"08:00:{i:02}", 12, "North") for i in range(30)]
        other = [(a, b, c, 1 + i % 2) for i, (a, b, c, d) in enumerate(events)]
        self.r.build([self.files("g", events)], [self.files("d", other)])
        self.assertFalse(self.r.auto_garages)
        self.assertEqual(self.n("select count(*) from windows"), 0)

    def test_date_shift_outside(self):
        ev = [(7, f"10:00:0{i}", 8, 1) for i in range(4)]
        other = [(10, t, b, g) for d, t, b, g in ev]
        self.r.build([self.files("g", ev)], [self.files("d", other)])
        self.assertEqual(self.n("select count(*) from windows"), 0)
        self.assertEqual(
            self.n("select count(*) from shifts where gds_day-gfl_day=3"), 4
        )
        self.assertEqual(
            self.n(
                "select count(*) from results where status='Possible GDS date shift'"
            ),
            8,
        )

    def test_sparse_coincidence(self):
        ev = [(7, "11:12:00", 7, 1)] * 5
        self.r.build(
            [self.files("g", ev)], [self.files("d", [(8, "11:12:00", 7, 1)] * 5)]
        )
        self.assertEqual(self.n("select count(*) from shifts"), 0)

    def test_intersection_and_duplicates(self):
        a = (7, "10:00:01", 8, 1)
        b = (7, "10:00:02", 8, 1)
        c = (7, "11:00:00", 8, 1)
        d = (7, "12:00:00", 8, 1)
        m = (8, "10:00:01", 9, 2)
        self.r.build(
            [
                self.files("g", [a, b, b, c, m]),
                self.files("g", [a, b, b, c, m], "copy"),
            ],
            [self.files("d", [b, b, c, d])],
        )
        self.assertEqual(self.r.duplicates, 5)
        self.assertEqual(
            self.n("select count(*) from results where covered and status='Matched'"), 6
        )
        self.assertEqual(self.n("select count(*) from results where not covered"), 3)

    def test_gaps(self):
        e = [(7, "09:00:00", 8, 1), (7, "12:00:00", 8, 1)]
        self.r.build(
            [self.files("g", e + [(7, "11:00:00", 9, 1)])], [self.files("d", e)]
        )
        self.assertEqual(
            self.n(
                "select count(*) from gaps where bus='9' and missing_in='GDS' and routes='10' and runs='22'"
            ),
            1,
        )

    def test_compressed(self):
        e = [(7, "09:00:00", 8, 1)]
        z = io.BytesIO()
        z.name = "a.zip"
        with zipfile.ZipFile(z, "w") as zipout:
            zipout.writestr("test.csv", self.files("g", e).read_bytes())
        d = io.BytesIO(gzip.compress(self.files("d", e).read_bytes()))
        d.name = "a.gz"
        a, b = unpack([z, d], self.root)
        self.r.build([a], [b])
        self.assertEqual(
            self.n("select count(*) from results where status='Matched'"), 2
        )


if __name__ == "__main__":
    unittest.main()
