"""Scope one service day without changing the user's comparison filters."""

from engine import quote

DIMS = ("garage", "bus", "route", "run", "trip")


def day_clause(parent, day, **fields):
    clauses = [f"({parent})", f"service_day={quote(day)}"]
    for key, value in fields.items():
        if key not in DIMS:
            raise ValueError("Unexpected field")
        clauses.append(f"{key}={quote(value)}")
    return " and ".join(clauses)


def trips(report, condition):
    return report.frame(
        f"""
    with summary as (
      select garage,bus,route,run,trip,
        sum(if(src='GFL',riders,0))::bigint as GFL,
        sum(if(src='GDS',riders,0))::bigint as GDS,
        countif(status<>'Matched') as exceptions,
        min(ts) as first_event,max(ts) as last_event
      from results where {condition} group by all)
    select garage,bus,route,run,trip,GFL,GDS,GFL-GDS as gap,exceptions,
       strftime(first_event,'%H:%M:%S') as first_seen,strftime(last_event,'%H:%M:%S') as last_seen
    from summary order by abs(GFL-GDS) desc,exceptions desc,first_event,garage,bus,route,run,trip"""
    )
