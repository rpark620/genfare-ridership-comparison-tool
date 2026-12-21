import datetime as dt
import time
import hashlib
from day_view import DIMS, day_clause, trips
import tempfile
from pathlib import Path
import pandas as pd
import altair as alt
import streamlit as st
from engine import Report, unpack, CODES, quote
from reported import Summary
from rider_scope import fare_report

RIDER_AGG = """sum(if(src='GFL',riders,0))::bigint GFL,sum(if(src='GDS',riders,0))::bigint GDS,
 sum(if(src='GFL',riders,-riders))::bigint difference"""
DETAIL_NOTE = "Partial rider detail. When GDS lacks rider quantities, only one-rider keys backed by RouteSum and manually verified one-rider TTPs qualify. The detail count must match RouteSum uses for that fare and route, by date when available. Unresolved groups are withheld on both sides. These allocations cannot identify individual riders with certainty."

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
    "GENFARE   /   IMPLEMENTATION ENGINEERING                                   •   V5.4"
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
        "Genfare Link · Ridership raw data",
        formats,
        True,
        on_change=reset,
    )
    gds = right.file_uploader(
        "GDS Legacy · Transaction Detail", formats, True, on_change=reset
    )
    rs = st.file_uploader(
        "GDS Legacy · RouteSum (By Route-Date preferred)",
        ["csv", "txt"],
        True,
        on_change=reset,
    )
    st.caption(
        "Use RouteSum CSV or TXT with explicit location IDs and all fare sections. Garage matching runs automatically."
    )
    full = st.checkbox(
        "I verified complete calendar days in both detail exports",
        on_change=reset,
        help="Check only when the exports span the whole day. Partial-day activity can be investigated, but RouteSum cannot be prorated.",
    )
    with st.popover("Advanced investigation settings", width="stretch"):
        days = st.number_input(
            "Maximum suspected date offset in days", 1, 60, 7, on_change=reset
        )
    go = st.button("Reconcile reports", type="primary", width="stretch")
if go:
    reset()
    if not gfl or not gds or not rs:
        st.warning("Add GFL Ridership, GDS Transaction Detail and GDS RouteSum.")
        st.stop()
    bar = st.progress(0.01, text="Preparing files")
    start = time.perf_counter()
    r = Report()
    try:
        summaries = []
        r.notes = []
        seen = set()
        for f in rs:
            try:
                summary = Summary(f.getvalue(), f.name)
            except (ValueError, IndexError, KeyError) as err:
                raise ValueError(f"{f.name} · Cannot validate RouteSum. {err}") from err
            keys = {(g, d) for g in summary.locations for d in summary.dates}
            if keys & seen:
                raise ValueError(
                    "Overlapping RouteSum location and date found. Use a single export per location and day."
                )
            seen.update(keys)
            summaries.append(summary)
            r.notes.extend(f"{f.name} · {note}" for note in summary.notes)
        with tempfile.TemporaryDirectory() as work:

            def files(group, side):
                folder = Path(work) / side
                folder.mkdir()
                paths = list(unpack(group, folder))
                return paths

            r.build(
                files(gfl, "GFL"),
                files(gds, "GDS"),
                CODES,
                summaries,
                full,
                days,
                lambda v, t: bar.progress(v, text=t),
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
        "The overview compares reported rider counts. Use Transaction Detail to investigate rider records."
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


def pick_row(frame, key, labels, rows=7):
    selected = st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        height=min(38 + 35 * rows, 38 + 35 * len(frame)),
        key=key,
        on_select="rerun",
        selection_mode="single-row",
        column_config=labels,
    )
    indices = selected.selection.rows
    return frame.iloc[indices[0]] if indices and indices[0] < len(frame) else None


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


def overview_charts():
    for i, summary in enumerate(r.summaries):
        if len(r.summaries) > 1:
            st.write(summary.name)
        parent = "covered and (" + summary.predicate + ")"
        valid = summary.dated and summary.confirmed and not summary.comparison.empty
        if valid:
            st.subheader("Daily ridership difference")
            st.caption(
                "GFL riders minus RouteSum riders · Shared reporting days · Independent of fare exclusions"
            )
            daily = summary.comparison.groupby("Period", as_index=False)[
                ["GFL", "GDS", "Difference"]
            ].sum()
        else:
            daily = df(f"""select service_day,sum(if(src='GFL',riders,0))::bigint GFL,
                sum(if(src='GDS',riders,0))::bigint GDS,sum(if(src='GFL',riders,-riders))::bigint difference
                from results where {parent} group by all order by service_day""")
            if daily.empty:
                st.info(
                    "No supported daily rider allocation. Use By Route-Date for daily totals."
                )
                continue
            st.subheader("Daily rider difference · supported fares only")
            st.caption(
                "Partial rider comparison. Active exclusions apply. Use By Route-Date and verify full days for complete daily totals."
            )
        inspect_day(
            daily, parent, reported=valid, identifier="overview" + str(i), chart=True
        )


def inspect_day(
    source, parent, by_bus=False, reported=False, identifier="main", chart=False
):
    # Key selections to the exact scope to avoid carrying a row index to a different date.
    tag = (
        f"day_{identifier}_{state.get('editor_revision',0)}_{state.get('detail_revision',0)}_"
        + hashlib.sha256(parent.encode()).hexdigest()[:16]
    )
    fields = {
        "service_day": "Date",
        "garage": "Garage",
        "bus": "Bus",
        "route": "Route",
        "run": "Run / block",
        "trip": "Trip",
        "GFL": "GFL riders",
        "GDS": "GDS riders",
        "difference": "Rider gap",
        "gap": "Rider gap",
        "exceptions": "Exceptions",
        "first_seen": "First rider record",
        "last_seen": "Last rider record",
    }
    data = source.copy().rename(
        columns={"Period": "service_day", "Difference": "difference"}
    )
    data["service_day"] = pd.to_datetime(data.service_day).dt.strftime("%Y-%m-%d")
    if data.empty:
        st.info("No supported riders in this selection.")
        return
    item = None
    if chart:
        st.caption(
            "Select a bar or a date row to investigate. Red shows fewer GFL riders and teal shows more. Only dates with activity are plotted."
        )
        item = chart_day(data, tag, reported)
    else:
        st.caption(
            "Select a row to inspect "
            + (
                "that bus on that date."
                if by_bus
                else "that date across the selected garages and buses."
            )
        )
    if item is None:
        item = pick_row(data, tag, fields)
    label = (
        "Bus comparison"
        if by_bus
        else ("Daily reported riders" if reported else "Daily activity")
    )
    st.download_button(
        "Download " + label,
        safe(data),
        label + ".csv",
        "text/csv",
        key=tag + "_csv",
        on_click="ignore",
    )
    if item is None:
        return
    day = item.service_day
    filters = {k: item[k] for k in ("garage", "bus")} if by_bus else {}
    condition = day_clause(parent, day, **filters)
    title = day + (f"  ·  Garage {item.garage}  ·  Bus {item.bus}" if by_bus else "")
    sub = tag + "_" + str(int(item.name))
    with st.container(border=True):
        head, back = st.columns([4, 1])
        head.subheader(title)
        if back.button("Close details", key=sub + "_back", width="stretch"):
            state["detail_revision"] = state.get("detail_revision", 0) + 1
            st.rerun()
        groups = trips(r, condition)
        if reported:
            st.write(
                f"Reported rider difference **{int(item.difference):+,}**. Trip totals below cover only allocatable riders."
            )
        if r.estimated["GDS"]:
            st.caption(DETAIL_NOTE)
        if groups.empty:
            st.info(
                "No supported rider records for this day. Check accounted-for fares and source coverage."
            )
            return
        x, y = int(groups.GFL.sum()), int(groups.GDS.sum())
        for cell, name, val in zip(
            st.columns(4),
            ["GFL riders", "GDS riders", "Rider gap", "Exception rows"],
            [fmt(x), fmt(y), f"{x-y:+,}", fmt(groups.exceptions.sum())],
        ):
            cell.metric(name, val)
        if (x == 0 and y > 0) or (y == 0 and x > 0):
            st.info(
                "Only "
                + ("GDS" if y else "GFL")
                + " has counted activity in this selection. Check time coverage and assignments before attributing a cause."
            )
        st.markdown("**Bus, route, run and trip breakdown**")
        st.caption(
            "Select a trip to narrow the transactions. A negative gap means more GDS riders than GFL riders. Times show the first and last selected riders."
        )
        focus = st.toggle(
            "Only groups with differences", value=False, key=sub + "_gaps"
        )
        shown = groups[(groups.gap != 0) | (groups.exceptions > 0)] if focus else groups
        if shown.empty:
            st.info("All groups balance with no flagged records.")
            return
        trip = pick_row(shown, sub + f"_trip_{focus}", fields)
        st.download_button(
            "Download trip breakdown",
            safe(shown),
            f"Trips_{day}.csv",
            "text/csv",
            key=sub + "_groups",
            on_click="ignore",
        )
        if trip is not None:
            condition = day_clause(condition, day, **{k: trip[k] for k in DIMS})
            st.write(
                f"**Bus {trip.bus} · Route {trip.route} · Run {trip.run} · Trip {trip.trip}**"
            )
            st.caption("Deselect the trip to see the day again.")
        elif focus:
            condition += f" and (garage,bus,route,run,trip) in (select (garage,bus,route,run,trip) from results where {condition} group by garage,bus,route,run,trip having sum(if(src='GFL',riders,-riders))<>0 or countif(status<>'Matched')>0)"
        st.markdown("**Transactions for this selection**")
        modes = {
            "Exceptions": "status<>'Matched'",
            "All rider records": "true",
            "GDS only": "src='GDS'",
            "GFL only": "src='GFL'",
        }
        key = (
            sub + f"_events_{focus}_" + (str(trip.name) if trip is not None else "day")
        )
        mode = st.radio(
            "Show transactions",
            list(modes),
            index=(
                0
                if (trip.exceptions if trip is not None else shown.exceptions.sum())
                else 1
            ),
            horizontal=True,
            key=key,
        )
        events = df(
            f"""select src,ts,garage,bus,box,route,run,trip,fare,product,kind,riders,basis,
            status,gap_hint,gfl_day,gds_day from results where {condition} and {modes[mode]} order by ts,bus,src,seq"""
        )
        st.caption(
            f"{len(events):,} rows · Only positive rider quantities are included. Downloads omit card data, driver identifiers and coordinates."
        )
        if not events.empty:
            st.dataframe(
                events,
                hide_index=True,
                width="stretch",
                column_config={
                    **fields,
                    "src": "Source",
                    "ts": "Timestamp",
                    "box": "Farebox",
                    "status": "Finding",
                },
            )
            st.download_button(
                "Download selected transactions",
                safe(events),
                f"Transactions_{day}.csv",
                "text/csv",
                key=key + "_csv",
                on_click="ignore",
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
        + ". Check Coverage for missing or ambiguous garage evidence."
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
    "Ridership configuration",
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
if page in ("Overview", "Ridership configuration"):
    st.sidebar.button("Clear analysis", on_click=reset)
    if page == "Overview":
        st.subheader("Reported ridership")
        st.caption(
            "Source totals include all uploaded dates and locations. Fare exclusions and rider filters never change these figures."
        )
        c1, c2 = st.columns(2)
        c1.metric("GFL · all uploaded riders", fmt(r.total_gfl))
        c2.metric(
            "RouteSum · all uploaded riders", fmt(sum(x.total for x in r.summaries))
        )
        available = [x.comparison for x in r.summaries if not x.comparison.empty]
        for x in r.summaries:
            st.write(
                f"**{min(x.dates)} – {max(x.dates)}**  ·  Locations {', '.join(sorted(x.locations))}  ·  {fmt(x.total)} reported GDS riders"
            )
            if x.positive:
                st.caption(
                    "RouteSum selects routes above zero. Unassigned and nonpositive GFL routes are outside this comparison."
                )
            if x.unsupported:
                st.warning("Cannot match report filters: " + ", ".join(x.unsupported))
            if x.comparison.empty:
                st.warning(
                    "No comparable period for this file. By Route requires all days and locations. Use By Route-Date for partial overlap."
                )
            else:
                st.caption(
                    f"{len(x.usable)} shared days · {x.skipped} days withheld · {x.removed:,} GFL riders omitted by the route filter in selected locations."
                )
        if not available:
            overview_charts()
            st.stop()
        if not r.summaries[0].confirmed:
            st.info(
                "RouteSum provides whole-day or period totals. Confirm complete calendar days in Source reports and comparison settings and reconcile again to compare totals. The investigation uses only overlapping observed times."
            )
            overview_charts()
            st.stop()
        allrows = pd.concat(available, ignore_index=True)
        st.subheader("Shared reporting periods")
        x, y, z = map(int, allrows[["GFL", "GDS", "Difference"]].sum())
        for cell, label, n in zip(
            st.columns(4),
            ["GFL riders", "RouteSum riders", "GFL − GDS", "Variance"],
            [fmt(x), fmt(y), f"{z:+,}", f"{z/y:+.3%}" if y else "—"],
        ):
            cell.metric(label, n)
        st.caption(
            "Only comparable files contribute. Unknown locations are excluded. Route differences can include assignment changes. A missing route row is treated as zero in that report."
        )
        detail_totals = (
            df("select " + RIDER_AGG + " from results where covered").fillna(0).iloc[0]
        )
        dx, dy, dz = map(int, detail_totals)
        if (
            r.estimated["GDS"]
            and all(s.usable == s.dates and s.confirmed for s in r.summaries)
            and x >= dx
            and y >= dy
        ):
            st.write("**How much can be traced to individual records?**")
            st.caption(
                "The detail subset leaves out unmatched control totals, unverified TTPs and accounted-for fares. Differences in the remainder cannot be assigned to buses from these records."
            )
            table(
                pd.DataFrame(
                    [
                        ["Supported detail", dx, dy, dz],
                        ["Outside detail", x - dx, y - dy, z - dz],
                        ["Reported total", x, y, z],
                    ],
                    columns=["Scope", "GFL riders", "GDS riders", "Difference"],
                ),
                "Ridership coverage",
            )
        if r.unknown:
            st.warning(
                f"{r.unknown:,} source rows have unresolved locations. Review Coverage before interpreting the difference."
            )
        overview_charts()
        for i, summary in enumerate(r.summaries):
            if summary.comparison.empty:
                continue
            st.write(summary.name)
            rows = summary.comparison
            if summary.gfl and summary.key_total is not None:
                keys = set(
                    summary.config.loc[summary.config["Legacy riders"].notna(), "Fare"]
                )
                gflkeys = sum(summary.gfl.get(k, 0) for k in keys)
                gdskeys = summary.key_total
                restgfl = int(rows.GFL.sum()) - gflkeys
                restgds = int(rows.GDS.sum()) - gdskeys
                st.write("Reported difference by fare group")
                table(
                    pd.DataFrame(
                        [
                            ["Keys and presets", gflkeys, gdskeys, gflkeys - gdskeys],
                            ["Other riders", restgfl, restgds, restgfl - restgds],
                        ],
                        columns=["Group", "GFL", "GDS", "Difference"],
                    ),
                    f"Rider groups {i+1}",
                )
                st.caption(
                    "Other riders are the remainder after the listed keys and presets. This breakdown uses no TTP estimates."
                )

            table(
                rows.sort_values("Difference", key=lambda x: x.abs(), ascending=False),
                f"Reported routes {i+1}",
            )
    else:
        st.subheader("Ridership configuration")
        st.write(
            "Use this to check whether a Key or TTP counted riders in Legacy before treating its events as missing boardings."
        )
        st.caption(
            "Evidence comes from each entire RouteSum export. These are inferred settings. Confirm them against the Legacy configuration before changing a fare."
        )
        for i, x in enumerate(r.summaries):
            st.write(x.name)
            st.caption(
                f"{min(x.dates)} – {max(x.dates)} · Locations {', '.join(sorted(x.locations))}"
            )
            if x.config.empty:
                st.warning("No validated fare matrices in this file.")
                continue
            cfg = x.config.copy()
            if not x.confirmed or not x.gfl:
                st.info(
                    "GFL fare comparison requires complete coverage of the same period and locations. Showing Legacy evidence only."
                )
                cfg = cfg.drop(columns=["GFL riders", "Review"], errors="ignore")
            st.markdown("**Keys and presets**")
            st.caption(
                "Enabled means counts agree on each route. Disabled means uses but no reported riders. Inconsistent means some counts differ. No uses means unknown."
            )
            mask = cfg.Fare.str.startswith("TTP ")
            table(cfg[~mask].drop(columns=["Uses"]), f"Key evidence {i+1}")
            if not x.key_routes.empty:
                with st.expander("Review key counts by route"):
                    table(x.key_routes.drop(columns=["Uses"]), f"Key routes {i+1}")
            st.markdown("**TTP evidence**")
            if x.key_total is not None and x.ttp_total is not None:
                st.write(
                    f"{x.total:,} riders − {x.key_total:,} key and preset riders = {x.total-x.key_total:,} remaining riders. Individual TTP rider quantities require confirmation."
                )
            st.caption(
                "The model tests one or zero riders per use for each TTP across routes. It assumes consistent settings and no other sources. Ties stay unknown. Model output is advisory only."
            )
            if x.fit:
                error, solutions, n = x.fit
                message = f"{solutions:,} best fit(s) across {n} routes · {error:,} total absolute rider discrepancy."
                if error:
                    st.warning(
                        message + " No exact fit. Possible settings are leads only."
                    )
                else:
                    st.info(message + " Exact fit under the model assumptions.")
            if r.estimated["GDS"]:
                options = cfg[
                    mask & cfg.Uses.fillna(0).gt(0) & cfg.Fare.isin(x.labels)
                ][["Fare", "Description", "Legacy evidence"]].reset_index(drop=True)
                if len(options):
                    st.write("**Verify one-rider TTPs**")
                    st.caption(
                        "Check only TTPs you have verified in Legacy to count exactly one rider per use for this entire report. Nothing is selected from a model prediction. Uncheck and apply to undo."
                    )
                    options.insert(
                        0, "Verified", options.Fare.isin(r.verified.get(i, set()))
                    )
                    with st.form(f"verify_{i}", enter_to_submit=False):
                        submit = st.form_submit_button(
                            "Apply verified TTPs", type="primary"
                        )
                        chosen = st.data_editor(
                            options,
                            hide_index=True,
                            width="stretch",
                            disabled=["Fare", "Description", "Legacy evidence"],
                            key=f"verified_{i}_{state.editor_revision}",
                        )
                    if submit:
                        try:
                            with st.spinner("Updating rider comparisons"):
                                r.verify_fares(
                                    {
                                        **r.verified,
                                        i: set(chosen.loc[chosen.Verified, "Fare"]),
                                    }
                                )
                            state.pop("export", None)
                            state.editor_revision += 1
                            st.rerun()
                        except ValueError as err:
                            st.error(str(err))
            if x.fit and x.fit[0] and x.fit[1] == 1:
                st.caption(
                    "Unexplained equals reported riders minus the model prediction, including key riders."
                )
                table(
                    x.residuals[x.residuals.Unexplained != 0],
                    f"Model discrepancies {i+1}",
                )
    st.stop()
if page == "Keys & TTPs":
    st.subheader("Ridership by fare")
    st.caption(
        "Full-period GDS keys use reported RouteSum riders. Partial periods use supported detail only. TTPs without confirmed rider quantities stay blank. Use Ridership configuration to verify TTPs."
    )
    for i, summary in enumerate(r.summaries):
        st.caption(f"Report {i+1} · {summary.name}")
    fares = fare_report(r)
    if fares.empty:
        st.warning("No validated fare breakdown. Use the reported totals in Overview.")
        st.stop()
    if (fares.Basis == "Shared subset").any():
        st.info(DETAIL_NOTE)
    visible = fares[fares.Difference.notna() & ~fares.Fare.isin(r.excluded)]
    if len(visible):
        x, y = int(visible["GFL riders"].sum()), int(visible["GDS riders"].sum())
        st.write("**Comparable fares only**")
        for cell, title, value in zip(
            st.columns(3),
            ["GFL riders", "GDS riders", "Remaining rider difference"],
            [fmt(x), fmt(y), f"{x-y:+,}"],
        ):
            cell.metric(title, value)
    else:
        st.info(
            "No comparable fares left. Check full period coverage, confirmed TTPs and exclusions."
        )
    missing = fares[fares.Difference.isna()]
    st.caption(
        f"{len(missing)} fare rows have no comparable quantity. They are omitted on both sides of this subtotal. Overview retains all reported riders."
    )
    editor = fares[fares.Difference.notna()].copy().reset_index(drop=True)
    if not editor.empty:
        st.write(
            "Mark a fare as accounted for to omit it from this subtotal and all rider investigations in this session. Restore all reverses these exclusions."
        )
        choices = editor.Fare.unique().tolist()
        if len(choices) == len(editor):
            editor.insert(0, "Accounted for", editor.Fare.isin(r.excluded))
            with st.form("fare_choices", enter_to_submit=False):
                submitted = st.form_submit_button(
                    "Reanalyze", type="primary", width="stretch"
                )
                updated = st.data_editor(
                    editor,
                    hide_index=True,
                    width="stretch",
                    key="accounted_" + str(state.get("editor_revision", 0)),
                    disabled=list(fares.columns),
                    column_config={
                        "Accounted for": st.column_config.CheckboxColumn(
                            "Accounted for", width=130
                        )
                    },
                )
            if submitted:
                apply_fares(
                    (r.excluded - set(choices))
                    | set(updated.loc[updated["Accounted for"], "Fare"])
                )
        else:
            with st.form("multi_choices"):
                selections = st.multiselect(
                    "Accounted for across all reports",
                    choices,
                    default=sorted(set(choices) & r.excluded),
                )
                if st.form_submit_button("Reanalyze"):
                    apply_fares((r.excluded - set(choices)) | set(selections))
            table(editor)
        st.download_button(
            "Download remaining fare differences",
            safe(visible),
            "Fare_differences.csv",
            "text/csv",
            on_click="ignore",
        )
    if len(missing):
        with st.expander(
            "Fares awaiting confirmation or complete coverage",
            expanded=not len(visible),
        ):
            table(missing, "Unresolved fares")
    if not len(visible):
        st.stop()
    st.subheader("Fare drill-down")
    fare = st.selectbox("Investigate fare", visible.Fare.unique().tolist())
    for i, s in enumerate(r.summaries):
        if i + 1 not in visible.loc[visible.Fare == fare, "Report"].tolist():
            continue
        if s.confirmed and s.usable == s.dates and fare in s.key_riders:
            legacy = s.key_riders[fare]
            gfl = dict(
                r.db.execute(
                    "select route,sum(riders) from mapped where src='GFL' and "
                    + s.predicate
                    + " and fare=? group by route",
                    [fare],
                ).fetchall()
            )
            routes = pd.DataFrame(
                [
                    (
                        k,
                        gfl.get(k, 0),
                        legacy.get(k, 0),
                        gfl.get(k, 0) - legacy.get(k, 0),
                    )
                    for k in sorted(set(gfl) | set(legacy))
                    if gfl.get(k, 0) or legacy.get(k, 0)
                ],
                columns=["Route", "GFL riders", "GDS riders", "Difference"],
            )
            st.write(f"**Report {i+1} · Reported key riders by route**")
            table(
                routes.sort_values(
                    "Difference", key=lambda v: v.abs(), ascending=False
                ),
                f"Reported key routes {i+1}",
            )
    dim = st.selectbox(
        "Break down supported rider records by",
        ["service_day", "garage", "bus", "route", "run", "trip"],
    )
    st.caption(
        DETAIL_NOTE if r.estimated["GDS"] else "Both reports provide rider quantities."
    )
    table(
        df(
            f"select {dim},{RIDER_AGG} from results where covered and fare=? group by all order by abs(difference) desc",
            [fare],
        ),
        "Supported fare riders",
    )
    st.stop()
if page == "Coverage":
    st.subheader("Source coverage")
    st.caption(
        "Raw file rows and times below are import diagnostics only. They are never treated as riders."
    )
    if r.estimated["GDS"]:
        st.write("**Allocation check**")
        st.caption(DETAIL_NOTE)
        table(
            df(
                """select report_id+1 as report,fare_id as fare,route_key as route,day_key as day,qty as expected_riders,
            case when exists(select 1 from allocated a where a.report_id=e.report_id and a.fare_id=e.fare_id and a.route_key=e.route_key and a.day_key=e.day_key) then 'Supported' else 'Withheld' end as allocation from evidence e order by allocation desc,report,fare,route"""
            ),
            "Rider allocation",
        )

    st.write(
        "Start here if data appears missing. Compare the dates, garages and hours in each file and see which events fell outside the shared windows."
    )
    st.caption(
        "Coverage uses all dated input rows before fare selection. Intervals describe observed activity. A gap alone cannot prove a system outage."
    )
    table(
        pd.DataFrame(r.info)
        .drop(columns=["Selected"])
        .assign(File=[f.name for f in gfl + gds])
        if len(r.info) == len(gfl + gds)
        else pd.DataFrame(r.info).drop(columns=["Selected"])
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
    st.write("Shared time windows before RouteSum filters")
    table(windows, "Shared intervals")
    st.write("Rider records outside shared windows")
    table(
        df(
            """select src,garage,service_day,bus,min(ts) first_event,max(ts) last_event,sum(riders)::bigint riders,
    string_agg(distinct route,', ' order by route) routes,string_agg(distinct run,', ' order by run) runs
    from results where not covered group by all order by service_day,garage,bus"""
        ),
        "Outside scope",
    )
    st.write("Rider detail included by source and basis")
    table(
        df(
            "select src,basis,sum(riders)::bigint as riders from results where covered group by all order by src,riders desc"
        ),
        "Rider sources",
    )
    st.stop()
if page == "Date shifts":
    st.subheader("Possible GDS posting delays")
    st.caption(
        "Scans supported rider records across the available dates. Withheld fare groups cannot be checked for date shifts. At least three distinct clock times must agree for the same garage, bus and date pair. Each event also needs the same route and fare. Positive offsets mean GDS recorded a later date. Scheduled repeats can coincide."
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
    if r.summaries[0].confirmed:
        comparisons = [x.comparison for x in r.summaries if not x.comparison.empty]
        if comparisons:
            official = sum(int(x.Difference.sum()) for x in comparisons)
            st.metric("Reported rider gap", f"{official:+,}")
            st.caption(
                "Full comparable scope. Rider filters and exclusions below apply only to investigation."
            )
    st.subheader("Rider filters")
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
        "No supported rider records in this selection. Check Coverage and verified TTPs. Missing detail does not imply zero riders."
    )
    st.stop()
st.subheader(
    "Ridership investigation · supported subset"
    if r.estimated["GDS"]
    else "Ridership investigation"
)
st.caption(
    DETAIL_NOTE if r.estimated["GDS"] else "Both sources supply rider quantities."
)
x, y, z = map(int, tot)
for cell, title, num in zip(
    st.columns(4),
    [
        "GFL riders",
        "GDS riders",
        "Remaining rider gap" if r.excluded else "Rider gap",
        "Variance",
    ],
    [fmt(x), fmt(y), f"{z:+,}", f"{z/y:+.4%}" if y else "—"],
):
    cell.metric(title, num)
if page == "Garage & bus gaps":
    st.subheader("Garage and bus ridership")
    display = st.radio(
        "Group activity by",
        ["Bus and day", "Day"],
        horizontal=True,
        key="view_activity",
    )
    by_bus = display == "Bus and day"
    dims = "garage,service_day,bus" if by_bus else "service_day"
    activity = df(
        f"select {dims},{agg} from scope group by all order by abs(difference) desc,service_day"
        + (",garage,bus" if by_bus else "")
    )
    inspect_day(
        activity,
        where,
        by_bus=by_bus,
        identifier="bus" if by_bus else "daily",
        chart=not by_bus,
    )
    st.markdown("**Activity gaps across the sidebar selection**")
    st.caption(
        "One-sided activity in 30-minute windows across the shared period. Times show observed events, not the exact start and end of an outage. See Coverage for absent garages and days."
    )
    st.caption(
        "Filters select which bus windows to show. Each window retains all routes and runs for context."
    )
    table(
        df(
            """select g.* exclude(events,units),g.units as riders from gaps g semi join (select distinct garage,service_day,bus,time_bucket(interval '30 minutes',ts) slot from scope) s
     using(garage,service_day,bus,slot) order by service_day,garage,bus,slot"""
        ),
        "Activity gaps",
    )
elif page == "Transactions":
    st.write(
        "Inspect rider records from both systems and export the rows that need investigation. Set the date or bus in the sidebar, or open a day directly in Garage & bus gaps."
    )
    st.caption(
        "All exceptions includes one-sided bus windows and suspected shifts. Unexplained only focuses on remaining unmatched events, counts and possible fare mismatches."
    )
    options = {
        "All exceptions": "status<>'Matched'",
        "Unexplained only": "status in ('Unmatched','Rider count differs','Possible fare mismatch')",
        "All rider records": "true",
    }
    for s in df("select distinct status from scope order by status").status:
        options[s] = "status=" + quote(s)
    mode = st.selectbox("Show", list(options))
    sql = (
        "select src,ts,garage,loc,inferred,bus,box,route,run,trip,fare,product,kind,riders,status,gap_hint,seq,gfl_day,gds_day,basis from scope where "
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
