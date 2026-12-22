import json, time, tempfile, hashlib
from pathlib import Path
import streamlit as st
import pandas as pd
import altair as alt
from engine import Report, unpack, quote, CODES
from profiles import read_pdf, validate
from reported import Summary
from day_view import trips, comparison, COUNTS

from presentation import (
    public_frame,
    public_name,
    display,
    label,
    legend,
    DEFAULTS,
    annotate,
    percent,
    fmt_pct,
    BARS,
)

st.set_page_config(page_title="Genfare | Ridership 6.4", layout="wide")
st.html("<style>" + Path(__file__).with_name("theme.css").read_text() + "</style>")
st.html(
    '<div class="brand">Genfare &nbsp; / &nbsp; Parallel Testing <small>V6.4</small></div>'
)
st.title("Ridership Reconciliation")
state = st.session_state


def reset():
    state.report.close()
    state.clear()


def sources():
    st.write(
        "Compare Genfare Link rider quantities with Legacy fares that count toward ridership."
    )
    left, right = st.columns(2)
    types = ["csv", "txt", "gz", "zip"]
    g = left.file_uploader("Genfare Link · Ridership Raw Data", types, True)
    d = right.file_uploader("GDS · Transaction Detail", types, True)
    files = left.file_uploader(
        "Fare Structures · One PDF Per Garage Or A Saved Profile",
        ["pdf", "json"],
        True,
    )
    rs = right.file_uploader("Optional RouteSum · Independent Check", ["csv", "txt"])
    profiles = []
    try:
        for file in files:
            if file.name.lower().endswith(".pdf"):
                profiles.append(read_pdf(file.getvalue()))
            else:
                profiles.extend(json.loads(file.getvalue()))
        if profiles:
            profiles = validate(profiles)
            st.subheader("Fare Structures")
            st.caption(
                "Each garage uses one fare structure for the entire comparison. Saved profile dates are ignored."
            )
            for p in profiles:
                with st.expander(
                    f"{p['garage']} · Version {p['version']} · {len(p['fares'])} Enabled Fares"
                ):
                    st.caption(p["agency"] + " · " + ", ".join(p["fares"]))
            st.download_button(
                "Save Reusable Configuration",
                json.dumps(profiles, indent=2),
                "fare_profile.json",
                on_click="ignore",
            )
    except Exception as e:
        st.error(f"Check your fare structure or saved profile. {e}")
        return
    full = st.checkbox(
        "Both exports cover full calendar days",
        help="Enable only for complete exports. Otherwise the first and last observed times for each garage and day bound the comparison.",
    )
    st.caption(
        "Default scope uses observed overlapping times. Full days still require both sources for each garage and date. Times are local as exported."
    )
    if st.button(
        "Reconcile Ridership",
        type="primary",
        width="stretch",
        disabled=not (g and d and profiles),
    ):
        r = Report()
        start = time.perf_counter()
        progress = st.progress(0)
        try:
            with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
                summaries = [Summary(rs.getvalue(), rs.name)] if rs else []
                r.build(
                    list(unpack(g, a)),
                    list(unpack(d, b)),
                    profiles,
                    full=full,
                    summaries=summaries,
                    progress=lambda x, y: progress.progress(
                        x, y.replace("GFL", "Genfare Link")
                    ),
                )
            r.elapsed = time.perf_counter() - start
            r.full = full
            state.report = r
            state.rev = 0
            state.filters = 0
        except Exception as e:
            r.close()
            progress.empty()
            st.error(f"Unable to reconcile. {e}".replace("GFL", "Genfare Link"))
            return
        st.rerun()


if "report" not in state:
    sources()
    st.stop()
r = state.report
df = r.frame


def export(frame, title):
    data = public_frame(annotate(frame, thresholds))
    for c in data.select_dtypes(include=["object", "string"]):
        data[c] = data[c].map(
            lambda s: (
                "'" + s
                if isinstance(s, str) and s.lstrip().startswith(("=", "+", "-", "@"))
                else s
            )
        )
    st.download_button(
        "Download " + label(title.replace(" ", "_")),
        data.rename(columns={"gap_pct": "gap_percent"})
        .to_csv(index=False)
        .encode("utf-8-sig"),
        title + ".csv",
        on_click="ignore",
    )


def columns(frame):
    cfg = {public_name(k): label(k) for k in frame.columns}
    if "unpaired_gfl" in frame:
        cfg["Unpaired Genfare Link"] = st.column_config.NumberColumn(
            "Unpaired Genfare Link", width=170
        )
    cfg["gap_pct"] = st.column_config.NumberColumn(
        "Gap %",
        help="Signed rider difference divided by the larger rider total for this row.",
    )
    if "assignment_mismatches" in frame:
        cfg["assignment_mismatches"] = st.column_config.NumberColumn(
            "Assignment Mismatches",
            help="Matched pairs with a different route, run, trip or driver. Each pair counts once per group.",
            width=184,
        )
    return cfg


def table(frame, name=None):
    st.dataframe(
        display(frame, thresholds),
        column_config=columns(frame),
        hide_index=True,
        width="stretch",
        height=min(420, 40 + 36 * max(len(frame), 1)),
    )
    if name:
        export(frame, name)


def pick(frame, key):
    if frame.empty:
        st.info("No rows for this selection.")
        return
    event = st.dataframe(
        display(frame, thresholds),
        column_config=columns(frame),
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        key=key
        + str(state.rev)
        + str(state.filters)
        + hashlib.md5(frame.to_csv(index=False).encode()).hexdigest()[:10],
        height=min(350, 40 + 36 * len(frame)),
    )
    if event.selection.rows:
        return frame.iloc[event.selection.rows[0]]


def chart_day(data, tag, reported):
    values = data.sort_values("service_day").copy()
    values["day_label"] = pd.to_datetime(values.service_day).dt.strftime(
        "%m/%d" if values.service_day.str[:4].nunique() == 1 else "%y/%m/%d"
    )
    values = annotate(values, thresholds)
    order = values.day_label.tolist()
    title = "Rider Gap"
    focus = alt.selection_point(
        name="pickday", fields=["service_day"], toggle=False, clear="dblclick"
    )
    stride = max(1, (len(order) + 29) // 30)
    plot = (
        alt.Chart(values)
        .mark_bar(cursor="pointer", cornerRadiusEnd=3)
        .encode(
            x=alt.X(
                "day_label:N",
                sort=order,
                title=None,
                axis=alt.Axis(
                    values=order[::stride],
                    labelAngle=-40 if len(order) > 14 else 0,
                    labelOverlap=True,
                ),
            ),
            y=alt.Y(
                "difference:Q",
                title=title,
                axis=alt.Axis(format=",", tickMinStep=1),
                scale=alt.Scale(zero=True),
            ),
            color=alt.Color(
                "Priority:N",
                scale=alt.Scale(domain=list(BARS), range=list(BARS.values())),
                legend=None,
            ),
            opacity=alt.condition(focus, alt.value(1), alt.value(0.42)),
            tooltip=[
                alt.Tooltip("service_day:N", title="Service Date"),
                alt.Tooltip("Priority:N"),
                alt.Tooltip("GFL:Q", title="Genfare Link Riders", format=","),
                alt.Tooltip(
                    "GDS:Q",
                    title="GDS riders",
                    format=",",
                ),
                alt.Tooltip("difference:Q", title="Genfare Link − GDS", format="+,"),
            ],
        )
        .add_params(focus)
    )
    baseline = (
        alt.Chart(pd.DataFrame({"level": [0]}))
        .mark_rule(color="#839298")
        .encode(y="level:Q")
    )
    selected = st.altair_chart(
        (baseline + plot).properties(height=245),
        width="stretch",
        key=tag + "_chart",
        on_select="rerun",
        selection_mode="pickday",
    )
    points = selected["selection"].get("pickday", [])
    if points:
        matches = data[data.service_day == points[0].get("service_day")]
        if len(matches) == 1:
            return matches.iloc[0]
    return None


def group(cond, dims):
    return comparison(r, cond, dims)


def totals(cond, source="results"):
    return tuple(
        int(v or 0)
        for v in r.db.execute(f"select {COUNTS} from {source} where {cond}").fetchone()
    )


def metrics(cond):
    a, b = totals(cond)
    for col, label, val in zip(
        st.columns(4),
        ["Genfare Link Riders", "GDS Reconstructed", "Genfare Link − GDS", "Gap %"],
        [f"{a:,}", f"{b:,}", f"{a-b:+,}", fmt_pct(percent(a, b))],
    ):
        col.metric(label, val)
    if r.excluded:
        x, y = totals(cond, "baseline")
        st.caption(
            f"Before exclusions · Genfare Link {x:,}  /  GDS {y:,}  /  Difference {x-y:+,}"
        )

    return a, b


def transactions(cond, tag):
    st.subheader("Transactions")
    only = st.toggle("Differences Only", value=True, key=tag + "diff")
    if only:
        cond += " and status<>'Matched'"
    sql = f"""select ts,src,garage,bus,route,run,trip,fare,riders,status,version,kind,product,box,driver,gfl_day,gds_day
    from results where {cond} order by ts,garage,bus,src"""
    n = r.db.execute(f"select count(*) from results where {cond}").fetchone()[0]
    st.caption(
        f"{n:,} records · Preview limited to 500. CSV includes the entire selection. Paired assignment differences may appear on both sides."
    )
    table(df(sql + " limit 500"))
    if n and (n <= 10000 or st.checkbox("Prepare Full Export", key=tag + "full")):
        export(df(sql), "Exceptions" if only else "Selected transactions")


def drill(cond, tag):
    st.subheader("Bus Activity")
    st.caption("Select a bus to narrow the trip and transaction tables.")
    buses = group(cond, "garage,bus")
    row = pick(buses, tag + "buses")
    if row is not None:
        cond += f" and garage={quote(row.garage)} and bus={quote(row.bus)}"
    st.subheader("Routes, Runs And Trips")
    st.caption(
        "Trip 0 includes blank, Not Set and zero trip values from either system."
    )
    detail = trips(r, cond)
    trip = pick(detail, tag + "trips")
    if trip is not None:
        cond += "".join(
            f" and {k}={quote(trip[k])}"
            for k in ["garage", "bus", "route", "run", "trip"]
        )
    export(detail, "Trip summary")
    transactions(cond, tag)


def change(fares):
    with st.spinner("Updating investigations from local data…"):
        r.reanalyze(fares)
    state.rev += 1
    st.rerun()


st.caption(
    f"{sum(i['Rows'] for i in r.info):,} source rows   /   {r.elapsed:.1f} s processing   /   {r.duplicates:,} overlapping copies removed   /   {'Full shared days' if r.full else 'Observed shared times'}"
)
if not r.outside.empty:
    st.warning(
        f"{len(r.outside)} garage-days have no shared window. See Data Quality for dates and sources."
    )
st.caption(
    "GDS uses the uploaded ridership definition and one rider per qualifying transaction when quantity is absent. RouteSum stays independent."
    if r.estimated["GDS"]
    else "GDS uses supplied rider quantities for enabled fares."
)
with st.sidebar:
    st.header("Investigation Filters")
    thresholds = DEFAULTS
    prefix = "f" + str(state.filters)
    low, high = r.db.execute(
        "select min(service_day),max(service_day) from windows"
    ).fetchone()
    dates = st.date_input(
        "Date Range", (low, high), min_value=low, max_value=high, key=prefix + "dates"
    )
    if len(dates) != 2:
        st.stop()
    a, b = st.columns(2)
    start = a.time_input("From", value="00:00", step=60, key=prefix + "lo")
    end = b.time_input("Through", value="23:59", step=60, key=prefix + "hi")
    minute = "(hour(ts)*60+minute(ts))"
    lo, hi = [t.hour * 60 + t.minute for t in (start, end)]
    times = (
        f"{minute} between {lo} and {hi}"
        if lo <= hi
        else f"({minute}>={lo} or {minute}<={hi})"
    )
    cond = f"covered and service_day between {quote(dates[0])} and {quote(dates[1])} and {times}"
    for k in ["garage", "bus", "route", "run", "trip", "fare"]:
        opts = [
            x[0]
            for x in r.db.execute(
                f"select distinct {k} from baseline where {cond} order by 1"
            ).fetchall()
        ]
        val = st.selectbox(k.title(), opts, index=None, key=prefix + k)
        if val is not None:
            cond += f" and {k}={quote(val)}"
    if st.button("Clear Filters"):
        state.filters += 1
        st.rerun()
    st.button("New Analysis", on_click=reset)
if r.excluded:
    a, b = st.columns([4, 1])
    a.info(
        "Accounted for across all dates and garages · " + ", ".join(sorted(r.excluded))
    )
    if b.button("Restore All", type="primary"):
        change([])

page = st.radio(
    "View",
    [
        "Overview",
        "Keys & TTPs",
        "Missing Activity",
        "Date Shifts",
        "Transactions",
        "Configuration",
        "Data Quality",
    ],
    horizontal=True,
    label_visibility="collapsed",
)
if page not in ["Configuration", "Data Quality", "Date Shifts"]:
    a, b = metrics(cond)

    if page != "Transactions":
        st.html(legend())
        st.caption(
            "Gaps of 1–9 riders are Minor. Larger gaps come first, sorted by percentage within each group."
        )
        with st.expander("How To Read The Counts"):
            st.write(
                "Gap % divides the signed difference by the larger rider count on the row. For gaps of 10 riders or more, Review starts at 0.1% and Major at 0.5% in either direction."
            )
            st.write(
                "Unpaired Genfare Link and Unpaired GDS count records without a match in the other system. Assignment Mismatches counts matched pairs with a different route, run, trip or driver once per group. A pair spanning two trips appears under both trips. The daily count includes it only once."
            )
            st.write(
                "Difference counts riders. The other columns count records or pairs. Opposing gaps can cancel, and a record can represent multiple riders. Filters apply after matching."
            )
if page == "Overview":
    for s in r.summaries:
        with st.expander(f"Independent RouteSum · {s.total:,} reported riders"):
            st.write(s.name)
            for note in s.notes:
                st.warning(str(note))
            if r.full and not s.comparison.empty:
                a, b = s.comparison[["GFL", "GDS"]].sum()
                st.write(
                    f"Comparable RouteSum scope · Genfare Link {a:,}  /  GDS reported {b:,}  /  Difference {a-b:+,}"
                )
                routes = s.comparison
                ranked = routes.assign(
                    volume=routes.Difference.abs(),
                    rate=[abs(percent(x, y)) for x, y in zip(routes.GFL, routes.GDS)],
                )
                ranked = ranked.assign(large=ranked.volume >= 10).sort_values(
                    ["large", "rate", "volume"], ascending=False
                )
                table(ranked[routes.columns].reset_index(drop=True), "Reported routes")
            else:
                st.info(
                    "Route comparison requires full-day coverage and supported RouteSum criteria."
                )
    st.subheader("Daily Rider Difference")
    st.caption(
        "Above zero means more Genfare Link riders. Below zero means more GDS riders. Select a bar or a date to investigate."
    )
    days = group(cond, "service_day::varchar service_day")
    if not days.empty:
        chosen = chart_day(
            days,
            "overview"
            + str(state.rev)
            + str(state.filters)
            + hashlib.md5(cond.encode()).hexdigest()[:8],
            False,
        )
        day = pick(days, "day" + (chosen.service_day if chosen is not None else ""))
        if day is not None:
            chosen = day
        if chosen is not None:
            st.subheader("Investigation · " + chosen.service_day)
            scope = cond + " and service_day=" + quote(chosen.service_day)
            metrics(scope)
            drill(scope, "daily")
        export(days, "Daily differences")
    else:
        st.info("No riders in this selection.")
elif page == "Keys & TTPs":
    st.subheader("Ridership By Fare")
    st.caption(
        "Check known differences and reanalyze. Each selected fare is excluded from both sources across all garages and dates. Restore All reverses this."
    )
    fares = group(cond, "fare")
    if not fares.empty:
        fares["Review"] = [
            (
                "Check Genfare Link setting or coverage"
                if a == 0
                else (
                    "Check Legacy definition or coverage"
                    if b == 0
                    else "Investigate" if a != b else "Balanced"
                )
            )
            for a, b in zip(fares.GFL, fares.GDS)
        ]
    if not fares.empty:
        fares.insert(0, "Accounted For", False)
        with st.form("fareform" + str(state.rev) + str(state.filters)):
            go = st.form_submit_button("Reanalyze", type="primary")
            edited = st.data_editor(
                display(fares, thresholds),
                key=f"fares-{state.rev}-{hashlib.md5(cond.encode()).hexdigest()}",
                column_config=columns(fares),
                disabled=[public_name(k) for k in fares.columns[1:]]
                + ["Priority", "gap_pct"],
                hide_index=True,
                width="stretch",
                height=430,
            )
            if go:
                change(set(edited.loc[edited["Accounted For"], "fare"]) | r.excluded)
        export(fares.iloc[:, 1:], "Fare differences")
        fare = st.selectbox("Inspect A Fare", fares.fare, index=None)
        if fare:
            drill(cond + " and fare=" + quote(fare), "fare")
    else:
        st.info("No remaining fares in this selection.")
elif page == "Missing Activity":
    st.subheader("Garage And Bus Differences")
    st.caption(
        "Select a row for that bus and date. Entirely absent garage-days appear under Data Quality."
    )
    by = group(cond, "garage,service_day::varchar service_day,bus")
    row = pick(by, "activity")
    export(by, "Bus comparison")
    if row is not None:
        scope = cond + "".join(
            f" and {k}={quote(row[k])}" for k in ["garage", "bus", "service_day"]
        )
        st.subheader(f"{row.service_day} · Bus {row.bus}")
        drill(scope, "missing")
    st.subheader("One-Sided Half Hours")
    st.caption(
        "Findings use all remaining fares before sidebar filters. Times show observed riders, not confirmed outages."
    )
    table(
        df(
            f"""select garage,bus,time_bucket(interval '30 minutes',ts) as slot, gap_hint,src as present_in,
    min(ts) first_seen,max(ts) last_seen,sum(riders)::bigint riders,string_agg(distinct route,', ') routes,string_agg(distinct run,', ') runs,string_agg(distinct trip,', ') trips from results where {cond} and gap_hint is not null group by all order by sum(riders) desc,slot"""
        ),
        "Activity gaps",
    )
elif page == "Date Shifts":
    st.subheader("Possible GDS Date Shifts")
    st.caption(
        "At least three distinct matching clock times on the same bus across dates up to seven days apart. Includes records outside shared time bounds. No dates are changed."
    )
    table(
        df(
            "select garage,bus,gfl_day,gds_day,gds_day-gfl_day as days_apart,count(*) matches,string_agg(distinct route,', ') routes from shifts group by all order by matches desc"
        ),
        "Shift summary",
    )
    table(
        df("select * from shifts order by garage,bus,gfl_day,clocktime"),
        "Shift evidence",
    )
elif page == "Transactions":
    transactions(cond, "all")
elif page == "Configuration":
    st.subheader("Legacy Ridership Definitions")
    for p in r.configs:
        st.write(
            f"**{p['garage']} · Location {p['location']} · Version {p['version']}**"
        )
        st.caption(f"{p['agency']} · Entire Comparison Period")
        st.write(", ".join(p["fares"]))
    st.download_button(
        "Save Configuration",
        json.dumps(r.configs, indent=2),
        "fare_profile.json",
        on_click="ignore",
    )
    st.caption(
        "GDS transaction codes considered when rider quantities are absent · "
        + CODES
        + ". DMP is excluded. FS is not used as a deployment version."
    )
    table(
        df(
            """select garage,version,fare,enabled,kind,eligible,count(*) records from classified where src='GDS' and fare<>'Unclassified' group by all order by garage,version,enabled desc,records desc"""
        ),
        "Configuration audit",
    )
else:
    st.subheader("Coverage And Source Checks")
    if not r.outside.empty:
        st.write("Garage-Days Without Shared Coverage")
        table(r.outside, "Outside coverage")
    st.write(f"All uploaded Genfare Link Riders · {r.total_gfl:,}")
    for a, b, n, _ in r.auto_garages:
        st.write(f"{a} → {b} · {n:,} matching signatures")
    if r.unresolved:
        st.warning("Unmatched garages · " + ", ".join(r.unresolved))
    table(
        df(
            """select garage,service_day,min(first_seen) filter(src='GFL') gfl_start,max(last_seen) filter(src='GFL') gfl_end,min(first_seen) filter(src='GDS') gds_start,max(last_seen) filter(src='GDS') gds_end,sum(inferred_rows) inferred from spans group by all order by count(distinct src),1,2"""
        ),
        "Source coverage",
    )
    table(
        df("select * from windows order by garage,service_day,lo"), "Comparison windows"
    )
    table(
        df(
            "select src,garage,covered,sum(riders)::bigint riders from baseline group by all"
        ),
        "Scope counts",
    )
    st.subheader("Records Requiring Review")
    st.caption(
        "Missing or zero bus, nonpositive or unusually large route, unclassified fare, or missing configuration. Flags do not remove records."
    )
    table(
        df(
            """select src,ts,garage,bus,route,run,trip,fare,kind,version from classified where eligible and (bus in ('','0','Not Set') or coalesce(try_cast(route as bigint),0) not between 1 and 999999 or fare='Unclassified' or version is null) order by ts"""
        ),
        "Quality review",
    )
