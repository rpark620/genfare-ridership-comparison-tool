import json, time, tempfile, hashlib
from pathlib import Path
import streamlit as st
import pandas as pd
import altair as alt
from engine import Report, unpack, quote, CODES
from profiles import read_pdf, validate
from reported import Summary
from day_view import trips

st.set_page_config(page_title="Ridership | 6.0", layout="wide")
st.markdown(
    """<style>
.block-container{padding-top:3.4rem;max-width:1550px}
[data-testid=stMetric]{background:#f2f8f7;color:#13393b;border-top:3px solid #21827a;border-radius:6px;padding:14px 18px}
h1,h2,h3{letter-spacing:-.035em} [data-testid=stSidebar]{min-width:275px}
</style>""",
    unsafe_allow_html=True,
)
st.caption("GENFARE    /    PARALLEL TESTING     •     6.0")
st.title("Ridership reconciliation")
state = st.session_state


def reset():
    state.report.close()
    state.clear()


def sources():
    st.write(
        "Compare GFL rider quantities with Legacy fares that count toward ridership."
    )
    left, right = st.columns(2)
    types = ["csv", "txt", "gz", "zip"]
    g = left.file_uploader("GFL · Ridership raw data", types, True)
    d = right.file_uploader("GDS · Transaction Detail", types, True)
    files = left.file_uploader(
        "Fare structures · One PDF per garage and version, or a saved profile",
        ["pdf", "json"],
        True,
    )
    rs = right.file_uploader("Optional RouteSum · Independent check", ["csv", "txt"])
    profiles = []
    try:
        for file in files:
            if file.name.lower().endswith(".pdf"):
                profiles.append(read_pdf(file.getvalue()))
            else:
                profiles.extend(json.loads(file.getvalue()))
        if profiles:
            validate(profiles)
            st.subheader("Deployment history")
            st.caption(
                "Use local deployment times in YYYY-MM-DD HH:MM format. Starts are inclusive. A blank end runs to the next start or the end of the analysis. A single undated version applies to the entire garage provisionally."
            )
            for i, p in enumerate(profiles):
                name = f"{p['garage']} · v{p['version']}"
                tag = str(i) + hashlib.sha256(json.dumps(p).encode()).hexdigest()[:12]
                with st.expander(f"{name}  /  {len(p['fares'])} fares", expanded=True):
                    st.caption(p["agency"] + " · " + ", ".join(p["fares"]))
                    a, b = st.columns(2)
                    p["start"] = a.text_input(
                        "Deployed from", p["start"], key="from" + tag
                    ).strip()
                    p["end"] = b.text_input(
                        "Until (exclusive)", p["end"], key="to" + tag
                    ).strip()
            validate(profiles)
            st.download_button(
                "Save reusable configuration",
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
        "Reconcile ridership",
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
                    progress=lambda x, y: progress.progress(x, y),
                )
            r.elapsed = time.perf_counter() - start
            r.full = full
            state.report = r
            state.rev = 0
            state.filters = 0
        except Exception as e:
            r.close()
            progress.empty()
            st.error(f"Unable to reconcile. {e}")
            return
        st.rerun()


if "report" not in state:
    sources()
    st.stop()
r = state.report
df = r.frame


def export(frame, title):
    data = frame.copy()
    for c in data.select_dtypes(include=["object", "string"]):
        data[c] = data[c].map(
            lambda s: (
                "'" + s
                if isinstance(s, str) and s.lstrip().startswith(("=", "+", "-", "@"))
                else s
            )
        )
    st.download_button(
        "Download " + title,
        data.to_csv(index=False).encode("utf-8-sig"),
        title + ".csv",
        on_click="ignore",
    )


def table(frame, name=None):
    st.dataframe(
        frame,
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
        frame,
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
    order = values.day_label.tolist()
    title = "Rider difference" if reported else "Rider gap"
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
                axis=alt.Axis(format="~s"),
                scale=alt.Scale(zero=True),
            ),
            color=alt.condition(
                alt.datum.difference < 0, alt.value("#CD5945"), alt.value("#118379")
            ),
            opacity=alt.condition(focus, alt.value(1), alt.value(0.42)),
            tooltip=[
                alt.Tooltip("service_day:N", title="Day"),
                alt.Tooltip("GFL:Q", title="GFL riders", format=","),
                alt.Tooltip(
                    "GDS:Q",
                    title="GDS riders",
                    format=",",
                ),
                alt.Tooltip("difference:Q", title=title, format="+,"),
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


counts = """sum(if(src='GFL',riders,0))::bigint GFL,sum(if(src='GDS',riders,0))::bigint GDS"""


def group(cond, dims, source="results"):
    return df(
        f"""with a as (select {dims},{counts},countif(status<>'Matched') exceptions
        from {source} where {cond} group by all)
        select *,GFL-GDS as difference from a order by abs(GFL-GDS) desc,exceptions desc,1"""
    )


def totals(cond, source="results"):
    return tuple(
        int(v or 0)
        for v in r.db.execute(f"select {counts} from {source} where {cond}").fetchone()
    )


def metrics(cond):
    a, b = totals(cond)
    for col, label, val in zip(
        st.columns(4),
        ["GFL riders", "GDS reconstructed", "GFL − GDS", "Variance"],
        [f"{a:,}", f"{b:,}", f"{a-b:+,}", f"{(a-b)/b:+.2%}" if b else "—"],
    ):
        col.metric(label, val)
    if r.excluded:
        a, b = totals(cond, "baseline")
        st.caption(
            f"Before exclusions · GFL {a:,}  /  GDS {b:,}  /  Difference {a-b:+,}"
        )


def transactions(cond, tag):
    st.subheader("Transactions")
    only = st.toggle("Differences only", value=True, key=tag + "diff")
    if only:
        cond += " and status<>'Matched'"
    sql = f"""select ts,src,garage,bus,route,run,trip,fare,riders,status,version,kind,product,box,driver,gfl_day,gds_day
    from results where {cond} order by ts,garage,bus,src"""
    n = r.db.execute(f"select count(*) from results where {cond}").fetchone()[0]
    st.caption(
        f"{n:,} records · Preview limited to 500. CSV includes the entire selection. Paired assignment differences may appear on both sides."
    )
    table(df(sql + " limit 500"))
    if n and (n <= 10000 or st.checkbox("Prepare full export", key=tag + "full")):
        export(df(sql), "Exceptions" if only else "Selected transactions")


def drill(cond, tag):
    st.subheader("Bus activity")
    st.caption("Select a bus to narrow the trip and transaction tables.")
    buses = group(cond, "garage,bus")
    row = pick(buses, tag + "buses")
    if row is not None:
        cond += f" and garage={quote(row.garage)} and bus={quote(row.bus)}"
    st.subheader("Routes, runs and trips")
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
        f"{len(r.outside)} garage-days have no shared window. See Data quality for dates and sources."
    )
if any(not p["start"] for p in r.configs):
    st.warning(
        "Provisional history · A deployment start is unknown. The corresponding configuration is assumed active from the beginning of coverage."
    )
st.caption(
    "GDS uses the uploaded ridership definition and one rider per qualifying transaction when quantity is absent. RouteSum stays independent."
    if r.estimated["GDS"]
    else "GDS uses supplied rider quantities for enabled fares."
)
with st.sidebar:
    st.header("Investigation filters")
    st.caption(
        "Applies to both sources independently. Configuration, date shifts, quality and reported totals retain full coverage."
    )
    prefix = "f" + str(state.filters)
    low, high = r.db.execute(
        "select min(service_day),max(service_day) from windows"
    ).fetchone()
    dates = st.date_input(
        "Date range", (low, high), min_value=low, max_value=high, key=prefix + "dates"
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
    if st.button("Clear filters"):
        state.filters += 1
        st.rerun()
    st.button("New analysis", on_click=reset)
if r.excluded:
    a, b = st.columns([4, 1])
    a.info(
        "Accounted for across all dates and garages · " + ", ".join(sorted(r.excluded))
    )
    if b.button("Restore all", type="primary"):
        change([])
page = st.radio(
    "View",
    [
        "Overview",
        "Keys & TTPs",
        "Missing activity",
        "Date shifts",
        "Transactions",
        "Configuration",
        "Data quality",
    ],
    horizontal=True,
    label_visibility="collapsed",
)
if page not in ["Configuration", "Data quality", "Date shifts"]:
    metrics(cond)
if page == "Overview":
    for s in r.summaries:
        with st.expander(f"Independent RouteSum · {s.total:,} reported riders"):
            st.write(s.name)
            for note in s.notes:
                st.warning(str(note))
            if r.full and not s.comparison.empty:
                a, b = s.comparison[["GFL", "GDS"]].sum()
                st.write(
                    f"Comparable RouteSum scope · GFL {a:,}  /  GDS reported {b:,}  /  Difference {a-b:+,}"
                )
                table(s.comparison, "Reported routes")
            else:
                st.info(
                    "Route comparison requires full-day coverage and supported RouteSum criteria."
                )
    st.subheader("Daily rider difference")
    st.caption(
        "Teal means more GFL riders. Red means more reconstructed GDS riders. Click a bar or select a day below."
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
    st.subheader("Ridership by fare")
    st.caption(
        "Check known differences and reanalyze. Each selected fare is excluded from both sources across all garages and dates. Restore all reverses this."
    )
    fares = group(cond, "fare")
    if not fares.empty:
        fares["Review"] = [
            (
                "Check GFL setting or coverage"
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
        fares.insert(0, "Accounted for", False)
        with st.form("fareform" + str(state.rev) + str(state.filters)):
            go = st.form_submit_button("Reanalyze", type="primary")
            edited = st.data_editor(
                fares,
                disabled=list(fares.columns[1:]),
                hide_index=True,
                width="stretch",
                height=430,
            )
            if go:
                change(set(edited.loc[edited["Accounted for"], "fare"]) | r.excluded)
        export(fares.iloc[:, 1:], "Fare differences")
        fare = st.selectbox("Inspect a fare", fares.fare, index=None)
        if fare:
            drill(cond + " and fare=" + quote(fare), "fare")
    else:
        st.info("No remaining fares in this selection.")
elif page == "Missing activity":
    st.subheader("Garage and bus differences")
    st.caption(
        "Select a row for that bus and date. Entirely absent garage-days appear under Data quality."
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
    st.subheader("One-sided half hours")
    st.caption(
        "Findings use all remaining fares before sidebar filters. Times show observed riders, not confirmed outages."
    )
    table(
        df(
            f"""select garage,bus,time_bucket(interval '30 minutes',ts) as slot, gap_hint,src as present_in,
    min(ts) first_seen,max(ts) last_seen,sum(riders)::bigint riders,string_agg(distinct route,', ') routes,string_agg(distinct run,', ') runs,string_agg(distinct trip,', ') trips from results where {cond} and gap_hint is not null group by all order by slot"""
        ),
        "Activity gaps",
    )
elif page == "Date shifts":
    st.subheader("Possible GDS date shifts")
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
    st.subheader("Legacy ridership definitions")
    for p in r.configs:
        st.write(
            f"**{p['garage']} · Location {p['location']} · Version {p['version']}**"
        )
        st.caption(
            f"{p['agency']}   /   {p['start'] or 'Assumed from start'}   →   {p['end'] or 'Open end'}"
        )
        st.write(", ".join(p["fares"]))
    st.download_button(
        "Save configuration",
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
    st.subheader("Coverage and source checks")
    if not r.outside.empty:
        st.write("Garage-days without shared coverage")
        table(r.outside, "Outside coverage")
    st.write(f"All uploaded GFL riders · {r.total_gfl:,}")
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
    st.subheader("Records requiring review")
    st.caption(
        "Missing or zero bus, nonpositive or unusually large route, unclassified fare, or missing configuration. Flags do not remove records."
    )
    table(
        df(
            """select src,ts,garage,bus,route,run,trip,fare,kind,version from classified where eligible and (bus in ('','0','Not Set') or coalesce(try_cast(route as bigint),0) not between 1 and 999999 or fare='Unclassified' or version is null) order by ts"""
        ),
        "Quality review",
    )
