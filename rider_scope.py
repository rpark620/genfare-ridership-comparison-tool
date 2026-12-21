"""Only allocate Legacy riders to detail when the source supports that allocation."""

import pandas as pd


def controls(summary, number, confirmed):
    rows = []
    for (date, route, fare), qty in summary.usage.items():
        if qty <= 0:
            continue
        if fare.startswith("TTP "):
            if fare not in confirmed:
                continue
            reason = "Confirmed TTP · RouteSum count matched"
        else:
            total = summary.key_uses.get(fare, {}).get(route, 0)
            count = summary.key_riders.get(fare, {}).get(route, 0)
            if total <= 0 or count != total:
                continue
            reason = "Key · RouteSum riders and uses matched"
        rows.append((number, route, fare, date, qty, reason))
    return rows


def rider_rows(r, verified):
    q = r.db.execute
    if not r.estimated["GDS"]:
        q("""create or replace temp view rider_rows as
             select *, 'Reported quantity' basis from mapped where riders>0""")
        return
    # Never assign a passenger solely from the transaction type.
    rows = []
    cases = []
    for i, x in enumerate(r.summaries):
        cases.append(f"when {x.predicate} then {i}")
        rows.extend(controls(x, i, verified.get(i, set())))
    if not cases:
        raise ValueError(
            "Legacy detail without rider quantities requires a RouteSum report."
        )
    q(
        "create or replace temp table evidence(report_id integer,route_key varchar, fare_id varchar, day_key varchar, qty bigint, reason varchar)"
    )
    if rows:
        data = pd.DataFrame(
            rows,
            columns=["report_id", "route_key", "fare_id", "day_key", "qty", "reason"],
        )
        r.db.register("control_input", data)
        q("insert into evidence select * from control_input")
        r.db.unregister("control_input")
    q(
        f"""create or replace temp view scoped_input as select *,case {' '.join(cases)} end batch,
      coalesce(cast(try_cast(route as bigint) as varchar),route) route_id from mapped"""
    )
    q("""create or replace temp table allocated as
      select e.* from evidence e join scoped_input m
        on batch=report_id and route_id=route_key and m.fare=fare_id
        and (day_key='' or m.service_day::varchar=day_key)
      where m.src='GDS' and m.eligible
      group by all having count(*)=e.qty""")
    # A failed reconciliation withholds the same route/fare period from BOTH sources.
    q("""create or replace temp view rider_rows as
      select m.* exclude(batch,route_id) replace(
        case when m.src='GDS' then 1::bigint else m.riders end as riders),
        if(m.src='GFL','Reported quantity',a.reason) basis
      from scoped_input m join allocated a on batch=report_id and route_id=route_key
        and fare=fare_id and (day_key='' or m.service_day::varchar=day_key)
      where (m.src='GFL' and m.riders>0) or (m.src='GDS' and m.eligible)""")


def fare_report(r):
    """Return only comparable rider counts. Unknown values remain null, never zero-filled."""
    out = []
    for i, s in enumerate(r.summaries):
        if s.unsupported:
            continue
        scope = s.confirmed and s.usable == s.dates and not s.comparison.empty
        verified = r.verified.get(i, set())
        supported = {
            fare: (int(a), int(b))
            for fare, a, b in r.db.execute(
                "select fare,sum(if(src='GFL',riders,0)),sum(if(src='GDS',riders,0)) from baseline where covered and "
                + s.predicate
                + " group by fare"
            ).fetchall()
        }
        listed = set()
        for fare, label, uses, riders, status in s.config.iloc[:, :5].itertuples(
            index=False, name=None
        ):
            if not (
                pd.notna(uses)
                and uses
                or pd.notna(riders)
                and riders
                or s.gfl.get(fare, 0)
            ):
                continue
            listed.add(fare)
            basis = "RouteSum riders"
            if pd.isna(riders):
                if fare in verified and fare.startswith("TTP ") and pd.notna(uses):
                    riders = int(uses)
                    basis = "Confirmed one rider per use"
                else:
                    basis = "Unresolved"
                    riders = None
            gfl = s.gfl.get(fare, 0) if scope else None
            if not scope or (not r.estimated["GDS"] and riders is None):
                if fare in supported:
                    gfl, riders = supported[fare]
                    basis = "Shared subset" if r.estimated["GDS"] else "Reported detail"
                else:
                    gfl = riders = None
            gap = gfl - riders if gfl is not None and riders is not None else None
            out.append([i + 1, fare, label, gfl, riders, gap, basis, status])
        for fare in sorted(set(supported) - listed):
            gfl, riders = supported[fare]
            out.append(
                [
                    i + 1,
                    fare,
                    "",
                    gfl,
                    riders,
                    gfl - riders,
                    "Shared subset" if r.estimated["GDS"] else "Reported detail",
                    "",
                ]
            )
    f = pd.DataFrame(
        out,
        columns=[
            "Report",
            "Fare",
            "Description",
            "GFL riders",
            "GDS riders",
            "Difference",
            "Basis",
            "Evidence",
        ],
    )
    for col in ["GFL riders", "GDS riders", "Difference"]:
        f[col] = f[col].astype("Int64")
    return f.sort_values(
        "Difference", key=lambda x: x.abs(), ascending=False, kind="stable"
    ).reset_index(drop=True)
