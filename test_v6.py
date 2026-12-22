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

    def test_profile_ignores_old_dates(self):
        a = dict(P, start="2026-12-01", end="2027-01-01", fares=["KEY 2", "TTP 5"])
        self.r.build([self.g], [self.d], validate(json.loads(json.dumps([a]))))
        self.assertNotIn("start", self.r.configs[0])
        self.assertEqual(trips(self.r, "covered").iloc[0].GDS, 3)
        self.r.reanalyze(["TTP 5"])
        self.assertEqual(trips(self.r, "covered").iloc[0].GDS, 2)
        self.r.reanalyze([])
        self.assertEqual(trips(self.r, "covered").iloc[0].GDS, 3)

    def test_zero_trip(self):
        self.g.write_text(
            self.g.read_text()
            .replace(",6,Key TWO", ",,Key TWO")
            .replace(",6,TTP 5", ",Not Set,TTP 5")
        )
        self.d.write_text(
            self.d.read_text().replace(",6,2,", ",0,2,").replace(",6,,5", ",0.0,,5")
        )
        self.r.build([self.g], [self.d], [dict(P, fares=["KEY 2", "TTP 5"])])
        rows = trips(self.r, "covered and paired")
        self.assertEqual(len(rows), 1)
        row = rows.iloc[0]
        self.assertEqual(
            (row.trip, row.GFL, row.GDS, row.assignment_mismatches), ("0", 2, 2, 0)
        )
        self.assertEqual(trips(self.r, "covered and trip='0'").iloc[0].difference, -1)

    def test_distinct_trip(self):
        self.d.write_text(self.d.read_text().replace(",6,2,", ",7,2,"))
        self.r.build([self.g], [self.d], [P])
        self.assertEqual(set(trips(self.r, "covered and paired").trip), {"6", "7"})

    def test_public_labels(self):
        import pandas as pd
        from presentation import public_frame

        data = public_frame(
            pd.DataFrame(
                dict(GFL=[1], unpaired_gfl=[1], src=["GFL"], gfl_day=["2026-11-13"])
            )
        )
        self.assertEqual(
            list(data.columns),
            ["Genfare Link", "Unpaired Genfare Link", "src", "Genfare Link Day"],
        )
        self.assertEqual(data.src.iloc[0], "Genfare Link")

    def test_percent(self):
        from presentation import percent, level

        for a, b, expected in [
            (0, 0, "Balanced"),
            (1, 0, "Minor"),
            (10000, 9999, "Minor"),
            (1000, 999, "Minor"),
            (10000, 9990, "Review"),
            (200, 199, "Minor"),
            (2000, 1990, "Major"),
            (0, 9, "Minor"),
            (0, 10, "Major"),
            (13154, 13211, "Review"),
            (16582, 16408, "Major"),
        ]:
            self.assertEqual(level(percent(a, b), a - b), expected)
            self.assertEqual(percent(a, b), -percent(b, a))
            self.assertEqual(percent(a, b), percent(100 * a, 100 * b))
        self.assertEqual(level(0.25, 10, (0.3, 1)), "Minor")

    def test_small_rows(self):
        import pandas as pd
        from presentation import annotate, legend

        self.assertNotIn("%", legend())
        half_hours = pd.DataFrame(
            dict(
                present_in=["GDS", "GFL", "GDS"],
                riders=[1, 7, 10],
                gap_hint=["gap"] * 3,
            )
        )
        self.assertEqual(
            annotate(half_hours).Priority.tolist(), ["Minor", "Minor", "Major"]
        )
        routes = pd.DataFrame(
            dict(GFL=[1, 0, 35], GDS=[0, 2, 35], Difference=[1, -2, 0])
        )
        self.assertEqual(
            annotate(routes).Priority.tolist(), ["Minor", "Minor", "Balanced"]
        )

    def test_fare_ranking(self):
        from day_view import comparison

        self.r.db.execute("""create table results as select * from (values
        ('A',1),('B',15),('C',110),('D',5),('E',10)) t(fare,riders)
        cross join (select 'GFL' src,false paired,false assignment,1 garage,1 bus,1 ts,1 seq)
        union all select 'B',25,'GDS',false,false,1,1,1,1
        union all select 'C',100,'GDS',false,false,1,1,1,1""")
        self.assertEqual(
            comparison(self.r, "true", "fare").fare.tolist(), ["E", "B", "C", "D", "A"]
        )

    def test_breakdown(self):
        from day_view import comparison

        self.d.write_text(
            self.d.read_text().replace("10:00:00,31,21,15,6", "10:00:00,31,22,15,6")
        )
        self.r.build([self.g], [self.d], [P])
        row = comparison(self.r, "covered", "service_day").iloc[0]
        self.assertEqual(
            (
                row.unpaired_gfl,
                row.unpaired_gds,
                row.assignment_mismatches,
                row.difference,
            ),
            (1, 1, 1, 0),
        )
        self.assertEqual(
            comparison(self.r, "covered and src='GDS'", "service_day")
            .iloc[0]
            .assignment_mismatches,
            1,
        )

    def test_style(self):
        from presentation import display, annotate
        import pandas as pd

        f = pd.DataFrame(
            dict(
                GFL=[10000] * 4,
                GDS=[10000, 9999, 9990, 9950],
                difference=[0, 1, 10, 50],
            )
        )
        html = display(f).to_html()
        for color in ["#F1F2F3", "#FFE8C8", "#FFDADA"]:
            self.assertIn(color, html)
        self.assertEqual(list(annotate(f).gap_pct), [0, 0.01, 0.1, 0.5])
        self.assertNotIn("Priority", f)

    def test_multiple_versions(self):
        with self.assertRaisesRegex(ValueError, "multiple"):
            resolve(
                [dict(P, start="2026-01-01"), dict(P, start="2026-11-01", version="2")],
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
