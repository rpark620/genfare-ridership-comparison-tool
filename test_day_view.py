import unittest
from engine import Report
from day_view import day_clause, trips


class DayRows(unittest.TestCase):
    def test_scope_and_trip(self):
        r = Report()
        self.addCleanup(r.close)
        r.db.execute("""create table results as select * from (values
        ('2026-11-13','1','16014','121','1201','a','GDS',1,'Unmatched','2026-11-13 09:01:00'::timestamp),
        ('2026-11-13','1','16014','121','1201','b','GDS',1,'Unmatched','2026-11-13 09:02:00'::timestamp),
        ('2026-11-13','1','16015','121','1201','b','GFL',3,'Unmatched','2026-11-13 09:03:00'::timestamp),
        ('2026-11-14','1','16014','121','1201','a','GFL',1,'Unmatched','2026-11-14 09:01:00'::timestamp))
        t(service_day,garage,bus,route,run,trip,src,riders,status,ts)""")
        day = "2026-11-13"
        self.assertEqual(trips(r, day_clause("true", day)).gap.sum(), 1)
        key = day_clause("route='121'", day, garage="1", bus="16014")
        rows = trips(r, key)
        self.assertEqual(rows.gap.sum(), -2)
        self.assertEqual(set(rows.trip), {"a", "b"})
        selected = trips(r, day_clause(key, day, trip="b"))
        self.assertEqual(selected.first_seen.tolist(), ["09:02:00"])
        self.assertTrue(trips(r, day_clause("route='10'", day)).empty)

    def test_reject_unknown_dimension(self):
        with self.assertRaises(ValueError):
            day_clause("true", "2026-11-13", extra="abc")
