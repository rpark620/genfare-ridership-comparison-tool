import datetime as dt
import time
import tempfile
from pathlib import Path
import pandas as pd
import streamlit as st
from engine import Report, unpack, CODES, TYPES, quote
from legacy_routesum import parse_routesum

st.set_page_config(page_title="Genfare | Ridership", layout="wide")
st.markdown(
    """<style>
.block-container{padding-top:3.2rem;max-width:1530px}
[data-testid="stMetric"]{border:1px solid #98aaba65;border-radius:12px;padding:12px 18px}
[data-testid="stMetricValue"]{font-size:1.85rem}
h1{letter-spacing:-.035em} h3{letter-spacing:-.015em}
</style>""",
    unsafe_allow_html=True,
)
st.caption(
    "GENFARE   /   IMPLEMENTATION ENGINEERING                                   •   V5.1"
)
st.title("Ridership reconciliation")
state = st.session_state


def reset():
    if "report" in state:
        state.pop("report").close()
    for k in list(state):
        if k.startswith("view_"):
            del state[k]
    state.pop("export", None)
    state["editor_revision"] = state.get("editor_revision", 0) + 1


with st.expander(
    "Source reports and comparison settings", expanded="report" not in state
):
    st.caption(
        "Use one agency per analysis. Drop multiple garages or dates together. For faster uploads, compress CSV files into a ZIP first."
    )
    left, right = st.columns(2)
    formats = ["csv", "txt", "zip", "gz"]
    gfl = left.file_uploader(
        "Genfare Link · Ridership or Transaction Details",
        formats,
        True,
        on_change=reset,
    )
    gds = right.file_uploader(
        "GDS Legacy · Transaction Detail", formats, True, on_change=reset
    )
    rs = st.file_uploader(
        "Optional · RouteSum reference", ["csv", "txt", "pdf"], True, on_change=reset
    )
    with st.popover("Garage mapping and fare rules", width="stretch"):
        st.caption(
            "Garage detection is automatic. Enter an override only if needed. Manual mappings apply to both systems."
        )
        aliases = st.text_area(
            "Optional garage overrides, one per line",
            placeholder="North=1",
            on_change=reset,
        )
        codes = st.text_input(
            "GDS transaction codes counted as candidates", CODES, on_change=reset
        )
        types = st.text_input(
            "GFL Transaction Details candidate names", TYPES, on_change=reset
        )
        exclude = st.text_input(
            "Exclude from candidate counts on both systems",
            placeholder="KEY B, TTP 90",
            on_change=reset,
        )
        st.caption(
            "Each selected detail event counts once. Dump keys are excluded. Rules never change reported Ridership values."
        )
        days = st.number_input(
            "Maximum suspected date offset in days", 1, 60, 7, on_change=reset
        )
        full = st.checkbox(
            "I confirm both exports cover complete calendar days",
            on_change=reset,
            help="Only dates present in both systems per garage qualify. Otherwise use overlapping observed file intervals.",
        )
    go = st.button("Reconcile reports", type="primary", width="stretch")
if go:
    reset()
    if not gfl or not gds:
        st.warning("Add at least one file from each system.")
        st.stop()
    bar = st.progress(0.01, text="Preparing files")
    start = time.perf_counter()
    r = Report()
    try:
        with tempfile.TemporaryDirectory() as work:

            def files(group, side):
                folder = Path(work) / side
                folder.mkdir()
                paths = list(unpack(group, folder))
                return paths

            r.build(
                files(gfl, "GFL"),
                files(gds, "GDS"),
                codes,
                types,
                exclude,
                aliases,
                full,
                days,
                lambda v, t: bar.progress(v, text=t),
            )
        r.references = []
        r.notes = []
        for f in rs:
            try:
                ref = parse_routesum(f, f.name).route_date_summary
                if ref.empty:
                    raise ValueError
                ref = ref.copy()
                ref["date"] = (
                    pd.to_datetime(ref.date, errors="coerce")
                    .dt.strftime("%Y-%m-%d")
                    .fillna("Entire file")
                )
                ref["file"] = f.name
                r.references.append(
                    ref.groupby(["file", "date"], as_index=False).ridership.sum()
                )
            except Exception:
                r.notes.append(
                    f"Could not read RouteSum {f.name}. Reconciliation continued."
                )
        r.elapsed = time.perf_counter() - start
        state.report = r
        bar.empty()
        st.rerun()
    except Exception as e:
        r.close()
        bar.empty()
        st.error(
            str(e)
            if isinstance(e, ValueError)
            else f"Import failed ({type(e).__name__}). Check CSV delimiters, file compression and available server memory. Try a smaller date range."
        )
        st.stop()
if "report" not in state:
    st.info(
        "Use the Genfare Link Ridership tab for actual rider counts. Transaction Details supports event comparison only."
    )
    st.stop()
r = state.report
df = r.frame


def safe(frame):
    copy = frame.copy()
    for col in copy.select_dtypes(include=["object", "string"]):
        copy[col] = (
            copy[col]
            .astype("string")
            .str.replace(r"^([\s]*[=@+\-])", r"'\1", regex=True)
        )
    return copy.to_csv(index=False).encode("utf-8-sig")


def table(data, name=None):
    if data.empty:
        st.caption("No records in this selection.")
        return
    st.dataframe(data, hide_index=True, width="stretch")
    if name:
        st.download_button(
            "Download " + name, safe(data), name + ".csv", "text/csv", on_click="ignore"
        )


def choose(label, options):
    return st.selectbox(
        label,
        [None] + list(options),
        format_func=lambda x: "All" if x is None else str(x),
        key="view_" + label,
    )


def fmt(v):
    return f"{int(v):,}"


st.caption(
    f'{sum(x["Rows"] for x in r.info):,} source records  ·  {r.elapsed:.1f} s processing  ·  {r.duplicates:,} overlapping copies removed'
)
for note in r.notes:
    st.warning(note)
if r.auto_garages:
    st.caption(
        "Auto-matched garages  ·  "
        + "   ·   ".join(
            f"{a} → {b} ({n:,} matching records)" for a, b, n, _ in r.auto_garages
        )
    )
if r.unresolved:
    st.warning(
        "Unmatched GFL locations: "
        + ", ".join(r.unresolved)
        + ". Check Coverage. If a location has another name in GDS, use Garage mapping and fare rules."
    )


def apply_fares(selection):
    if selection != r.excluded:
        try:
            with st.spinner("Reanalyzing saved transactions…"):
                r.reanalyze(selection)
        except Exception:
            st.error("Could not recompute. Your previous comparison is still active.")
            st.stop()
        state.pop("export", None)
        state["editor_revision"] = state.get("editor_revision", 0) + 1
        st.rerun()


if r.excluded:
    left, right = st.columns([4, 1])
    left.info(
        "Accounted for on both systems across this analysis  ·  "
        + ", ".join(sorted(r.excluded))
    )
    if right.button("Restore all", width="stretch"):
        apply_fares(set())
windows = df("from windows order by service_day,garage,lo")
flagged = int(df("select count(*) n from shifts").iat[0, 0])
if flagged:
    st.warning(
        f"{flagged:,} possible cross-date pairs. Review Date shifts. No dates were changed."
    )
if windows.empty:
    st.warning(
        "No common time window for the matched garages. Check Coverage for source dates and locations."
    )
pages = [
    "Overview",
    "Keys & TTPs",
    "Garage & bus gaps",
    "Date shifts",
    "Transactions",
    "Coverage",
]
page = st.radio(
    "Investigation",
    pages,
    horizontal=True,
    label_visibility="collapsed",
    key="view_page",
)
if page == "Coverage":
    st.subheader("Source coverage")
    st.caption(
        "Coverage uses all dated input rows before fare selection. Intervals describe observed activity. A gap alone cannot prove a system outage."
    )
    table(
        pd.DataFrame(r.info).assign(File=[f.name for f in gfl + gds])
        if len(r.info) == len(gfl + gds)
        else pd.DataFrame(r.info)
    )
    table(
        df(
            """select garage,service_day,string_agg(distinct src,', ' order by src) systems,
     case when count(distinct src)=1 then 'Missing '||if(min(src)='GFL','GDS','GFL')
     when not exists (select 1 from windows w where w.garage=s.garage and w.service_day=s.service_day)
     then 'No shared time' else 'Shared' end coverage,
     sum(inferred_rows)::bigint inferred_rows from spans s group by garage,service_day order by service_day,garage"""
        ),
        "Garage coverage",
    )
    st.write("Observed by file · zero-based file numbers, GFL first")
    table(df("from spans order by file_no,garage,service_day"), "Source intervals")
    st.write("Included time windows")
    table(windows, "Shared intervals")
    st.write("Events excluded by time or garage")
    table(
        df(
            """select src,garage,service_day,bus,min(ts) first_event,max(ts) last_event,count(*) events,
    string_agg(distinct route,', ' order by route) routes,string_agg(distinct run,', ' order by run) runs
    from results where not covered group by all order by service_day,garage,bus"""
        ),
        "Outside scope",
    )
    st.write("Transaction rules")
    table(
        df(
            "select src,kind,eligible,count(*) events from mapped group by all order by src,events desc"
        ),
        "Event selection",
    )
    st.stop()
if page == "Date shifts":
    st.subheader("Possible GDS posting delays")
    st.caption(
        "Scans all uploaded dates, including excluded periods. At least three distinct clock times must agree for the same garage, bus and date pair. Each event also needs the same route and fare. Positive offsets mean GDS recorded a later date. Scheduled repeats can coincide."
    )
    table(
        df(
            """select garage,bus,gfl_day,gds_day,gds_day-gfl_day offset_days,min(clocktime) first_clock,max(clocktime) last_clock,
    count(*) pairs,string_agg(distinct route,', ') routes from shifts group by all order by pairs desc"""
        ),
        "Date shift groups",
    )
    if flagged:
        table(df("from shifts order by garage,bus,gfl_day,clocktime"), "Clock evidence")
    st.stop()
if windows.empty:
    st.stop()
with st.sidebar:
    st.subheader("Comparison filters")
    st.caption(
        "Filters apply to both sources independently. Coverage and Date shifts ignore sidebar filters. Source intervals always retain original coverage."
    )
    a, b = windows.service_day.min().date(), windows.service_day.max().date()
    dates = st.date_input("Date range", (a, b), a, b, key="view_dates")
    if len(dates) != 2:
        st.stop()
    c, d = st.columns(2)
    t1 = c.time_input("From", dt.time.min, step=60, key="view_t1")
    t2 = d.time_input("Through", dt.time(23, 59), step=60, key="view_t2")
    if t1 > t2:
        st.warning("Select an end time after the start.")
        st.stop()
    where = f"covered and service_day between '{dates[0]}' and '{dates[1]}' and ts::time between '{t1}' and '{t2:%H:%M}:59.999999'"
    for field in ["garage", "bus", "route", "run", "fare"]:
        opt = df(f"select distinct {field} v from baseline where {where} order by v").v
        value = choose("Run / block" if field == "run" else field.title(), opt)
        if value is not None:
            where += f" and {field}={quote(value)}"
    if st.button("Clear filters"):
        for key in list(state):
            if key.startswith("view_") and key != "view_page":
                del state[key]
        st.rerun()
    st.button("Clear analysis", on_click=reset)
r.db.execute(
    "create or replace temp view scope as select * from results where " + where
)
agg = """sum(if(src='GFL',riders,0))::bigint GFL,sum(if(src='GDS',riders,0))::bigint GDS,
 sum(if(src='GFL',riders,-riders))::bigint difference"""
tot = df(f"select {agg} from scope").iloc[0]
if r.excluded:
    base = df(f"select {agg} from baseline where {where}").iloc[0]
    if not pd.isna(base.iloc[0]):
        bx, by, bz = map(int, base)
        st.caption(
            f"Before exclusions in this selection  ·  GFL {bx:,}  ·  GDS {by:,}  ·  Difference {bz:+,}"
        )
        tot = tot.fillna(0)
if pd.isna(tot.iloc[0]):
    st.info(
        "No selected transactions in the shared window. Check Coverage or clear filters."
    )
    st.stop()
x, y, z = map(int, tot)
for cell, title, num in zip(
    st.columns(4),
    [
        "GFL " + ("events" if r.estimated["GFL"] else "riders"),
        "GDS " + ("events" if r.estimated["GDS"] else "riders"),
        "Remaining difference" if r.excluded else "GFL − GDS",
        "Variance",
    ],
    [fmt(x), fmt(y), f"{z:+,}", f"{z/y:+.2%}" if y else "—"],
):
    cell.metric(title, num)
if any(r.estimated.values()):
    st.caption(
        "Detail counts are candidate boarding events. The difference is provisional. GDS Transaction Detail does not specify whether each fare counted as ridership."
    )
if page == "Overview":
    missing = df(
        "select garage,service_day,min(src) available_in from spans group by all having count(distinct src)=1"
    )
    if not missing.empty:
        st.warning(
            f"{len(missing)} garage-days appear in one source only. Review Coverage for dates, buses, routes and runs excluded from totals."
        )
    st.subheader("Daily comparison")
    daily = df(f"select service_day,{agg} from scope group by all order by service_day")
    if len(daily) > 1:
        st.bar_chart(
            daily, x="service_day", y="difference", color="#0C887B", height=180
        )
    table(daily, "Daily comparison")
    st.subheader("What differs")
    table(
        df(f"select status,{agg} from scope group by all order by abs(difference) desc")
    )
    st.caption(
        "Assignment differences are paired events with different route, run, trip or driver information. Filters can hide one side of a pair."
    )
    if r.references:
        st.subheader("RouteSum · reported riders")
        st.caption(
            "Separate full-day reference by file. Only shared dates are shown for dated reports. Confirm garage scope before comparing. Undated totals cover the entire file. Neither time nor bus filters apply."
        )
        ref = pd.concat(r.references)
        valid = set(windows.service_day.dt.strftime("%Y-%m-%d"))
        table(
            ref[
                (ref.date == "Entire file")
                | (
                    ref.date.isin(valid)
                    & ref.date.between(str(dates[0]), str(dates[1]))
                )
            ],
            "RouteSum reference",
        )
    st.caption(
        f"{r.unknown:,} source rows have unresolved garages. See Coverage for excluded periods and inferred locations."
    )
elif page == "Keys & TTPs":
    st.subheader("Fare differences")
    st.write(
        "Check **Accounted for**, then select **Reanalyze**. This removes every transaction for each checked fare from both systems across all dates and garages. Uncheck a fare to restore it."
    )

    st.caption(
        "A one-sided fare can indicate a disabled ridership setting, a code mapping issue or missing data. Verify the fare configuration before attributing a cause."
    )
    fares = df(
        f"""with counts as (select fare,{agg},count(distinct bus) buses,count(distinct service_day) active_days,
     countif(status='Possible fare mismatch') possible_recodes from scope group by all)
     select *,case when GFL=0 and GDS>0 then 'Check GFL setting / mapping'
     when GDS=0 and GFL>0 then 'Check GDS setting / mapping'
     when difference<>0 then 'Review' else 'Balanced' end finding from counts order by abs(difference) desc,fare"""
    )
    editor = fares.copy()
    if r.excluded:
        previous = df(
            f"""select fare,{agg},count(distinct bus) buses,count(distinct service_day) active_days,
         0 possible_recodes,'Accounted for' finding from baseline where {where}
         and fare in ({','.join(quote(x) for x in sorted(r.excluded))}) group by all order by fare"""
        )
        editor = pd.concat([editor, previous], ignore_index=True)
    editor.insert(0, "Accounted for", editor.fare.isin(r.excluded))
    with st.form("fare_choices", enter_to_submit=False):
        submitted = st.form_submit_button("Reanalyze", type="primary", width="stretch")
        changes = st.data_editor(
            editor,
            key="accounted_" + str(state.get("editor_revision", 0)),
            hide_index=True,
            width="stretch",
            height=min(700, 40 + 35 * len(editor)),
            column_config={
                "Accounted for": st.column_config.CheckboxColumn(
                    "Accounted for", width=125
                ),
                "fare": "Key / TTP",
                "difference": "Difference",
                "active_days": "Days",
                "buses": "Buses",
                "finding": "Finding",
                "possible_recodes": "Possible recodes",
            },
            disabled=list(fares.columns),
        )
    if submitted:
        selected = set(changes.loc[changes["Accounted for"], "fare"])
        apply_fares((r.excluded - set(editor.fare)) | selected)
    if fares.empty:
        st.info(
            "All fares in this selection have been accounted for. Uncheck rows above or restore all."
        )
        st.stop()
    st.download_button(
        "Download remaining fare differences",
        safe(fares),
        "Fare_differences.csv",
        "text/csv",
        on_click="ignore",
    )
    chosen = st.selectbox("Investigate fare", fares.fare.tolist())
    dim = st.selectbox(
        "Break down by",
        ["service_day", "garage", "bus", "route", "run", "trip", "product", "kind"],
    )
    table(
        df(
            f"select {dim},{agg} from scope where fare=? group by all order by abs(difference) desc",
            [chosen],
        ),
        "Fare detail",
    )
    st.caption(
        "Product names and transaction types can differ between systems. Use the sidebar fare filter to inspect individual events in Transactions."
    )
elif page == "Garage & bus gaps":
    st.subheader("Garage and bus activity")
    table(
        df(
            f"select garage,service_day,bus,{agg} from scope group by all order by abs(difference) desc"
        ),
        "Bus comparison",
    )
    st.caption(
        "One-sided activity in 30-minute windows across the shared period. Times show observed events, not the exact start and end of an outage. See Coverage for absent garages and days."
    )
    st.caption(
        "Filters select which bus windows to show. Each window retains all routes and runs for context."
    )
    table(
        df(
            """select g.* from gaps g semi join (select distinct garage,service_day,bus,time_bucket(interval '30 minutes',ts) slot from scope) s
     using(garage,service_day,bus,slot) order by service_day,garage,bus,slot"""
        ),
        "Activity gaps",
    )
elif page == "Transactions":
    st.subheader("Transaction investigation")
    st.caption(
        "All exceptions includes one-sided bus windows and suspected shifts. Unexplained only focuses on remaining unmatched events, counts and possible fare mismatches."
    )
    options = {
        "All exceptions": "status<>'Matched'",
        "Unexplained only": "status in ('Unmatched','Rider count differs','Possible fare mismatch')",
        "All events": "true",
    }
    for s in df("select distinct status from scope order by status").status:
        options[s] = "status=" + quote(s)
    mode = st.selectbox("Show", list(options))
    sql = (
        """select src,ts,garage,loc,inferred,bus,box,route,run,trip,fare,product,kind,riders,status,gap_hint,seq,gfl_day,gds_day,
    if(src='GFL',"""
        + quote("candidate" if r.estimated["GFL"] else "reported")
        + ","
        + quote("candidate" if r.estimated["GDS"] else "reported")
        + ") basis from scope where "
        + options[mode]
    )
    n = df("select count(*) from (" + sql + ")").iat[0, 0]
    st.caption(
        f"{n:,} rows · Preview shows up to 500. Export includes every selected row. No card numbers, track data, GPS or driver IDs. Review operational identifiers before sharing externally."
    )
    table(df(sql + " order by ts,bus limit 500"))
    if n and st.button("Prepare CSV for investigation"):
        with st.spinner("Preparing all selected rows"):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "events.csv"
                # Escape spreadsheet formula prefixes without creating a full pandas copy.
                names = [
                    "garage",
                    "loc",
                    "bus",
                    "box",
                    "route",
                    "run",
                    "trip",
                    "fare",
                    "product",
                    "kind",
                ]
                clean = ",".join(
                    f"""case when regexp_matches({col},'^[[:space:]]*[-+=@]') then chr(39)||{col} else {col} end as {col}"""
                    for col in names
                )
                r.db.execute(
                    f"copy (select * replace ({clean}) from ({sql})) to {quote(path)} (format csv,header true)"
                )
                state.export = (where, mode, path.read_bytes())
    if "export" in state and state.export[:2] == (where, mode):
        st.download_button(
            "Download transaction CSV",
            state.export[2],
            "Genfare_investigation.csv",
            "text/csv",
            on_click="ignore",
        )
