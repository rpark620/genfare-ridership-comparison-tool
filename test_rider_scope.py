import unittest
from pathlib import Path
import pandas as pd
from engine import Report
from reported import Summary
from test_reported import SAMPLE
from rider_scope import fare_report


class RiderScope(unittest.TestCase):
    def build(self, extra=False, explicit=False):
        r = Report()
        self.addCleanup(r.close)
        s = Summary(SAMPLE, "both days")
        parent = Path(r.temp.name)
        g = parent / "g.csv"
        d = parent / "d.csv"
        ga = ["Location,Transaction Time,Bus Number,Route,Key/TTP,Ridership"]
        da = [
            "Location,date_time,bus,Route,Keys,TTP,Transaction_Types"
            + (",Ridership" if explicit else "")
        ]
        for day in [7, 8]:
            stamp = f"2026-12-{day:02} 08:00:00"
            ga.extend(
                [
                    f"1,{stamp},5,10,Key ONE,1",
                    f"1,{stamp},5,10,Key FOUR,0",
                    f"1,{stamp},5,10,TTP 1,{day-6}",
                ]
            )
            for key, ttp, n, qty in [
                ("1", "", 1, 2),
                ("4", "", day - 3, 0),
                ("", "1", day - 6, 1),
                ("", "2", day - 5, 0),
                ("", "", 1, 0),
            ]:
                da.extend(
                    [
                        f"1,{stamp},5,10,{key},{ttp},119 - Got fare"
                        + (f",{qty}" if explicit else "")
                    ]
                    * n
                )
        if extra:
            da.append("1,2026-12-07 09:00:00,5,10,1,,119 - Got fare")
        g.write_text("\n".join(ga) + "\n")
        d.write_text("\n".join(da) + "\n")
        r.build([g], [d], summaries=[s], full=True)
        return r

    def test_only_positive_riders(self):
        r = self.build()
        self.assertEqual(
            r.db.execute("select distinct fare from results").fetchall(), [("KEY 1",)]
        )
        self.assertEqual(
            r.db.execute("select sum(riders) from results").fetchone()[0], 4
        )
        fares = fare_report(r).set_index("Fare")
        self.assertEqual(fares.at["KEY 4", "GDS riders"], 0)
        self.assertTrue(pd.isna(fares.at["TTP 1", "GDS riders"]))
        self.assertTrue(pd.isna(fares.at["TTP 2", "Difference"]))
        self.assertEqual(r.db.execute("select count(*) from gaps").fetchone()[0], 0)

    def test_confirm_and_revoke(self):
        r = self.build()
        r.verify_fares({0: {"TTP 1"}})
        self.assertEqual(fare_report(r).set_index("Fare").at["TTP 1", "GDS riders"], 3)
        self.assertEqual(
            r.db.execute("select sum(riders) from results where src='GDS'").fetchone()[
                0
            ],
            5,
        )
        r.reanalyze({"TTP 1"})
        self.assertEqual(
            r.db.execute("select sum(riders) from results where src='GDS'").fetchone()[
                0
            ],
            2,
        )
        r.reanalyze([])
        r.verify_fares({})
        self.assertEqual(
            r.db.execute(
                "select count(*) from results where fare like 'TTP%'"
            ).fetchone()[0],
            0,
        )

    def test_reject_over_total(self):
        r = self.build()
        with self.assertRaises(ValueError):
            r.verify_fares({0: {"TTP 2"}})
        self.assertEqual(r.verified, {})

    def test_withhold_disagreeing_control_both_sides(self):
        r = self.build(extra=True)
        self.assertEqual(
            r.db.execute(
                "select count(*) from results where service_day='2026-12-07'"
            ).fetchone()[0],
            0,
        )
        self.assertEqual(fare_report(r).set_index("Fare").at["KEY 1", "GDS riders"], 2)

    def test_explicit_quantities(self):
        r = self.build(explicit=True)
        self.assertEqual(
            r.db.execute("select sum(riders) from results where src='GDS'").fetchone()[
                0
            ],
            7,
        )
        self.assertEqual(
            r.db.execute("select count(*) from results where riders<=0").fetchone()[0],
            0,
        )
