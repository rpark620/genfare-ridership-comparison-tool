"""Shared SPX presentation for reconciliation results."""

import pandas as pd

COLORS = {
    "Balanced": "#FFFFFF",
    "Minor": "#F1F2F3",
    "Review": "#FFE8C8",
    "Major": "#FFDADA",
}
INK = {
    "Balanced": "#002F6C",
    "Minor": "#575756",
    "Review": "#794006",
    "Major": "#981000",
}
BARS = {
    "Balanced": "#FFFFFF",
    "Minor": "#999A99",
    "Review": "#E28C24",
    "Major": "#E10600",
}


DEFAULTS = (0.10, 0.50)


def percent(a, b):
    a, b = int(a), int(b)
    return 100 * (a - b) / max(a, b) if max(a, b) else 0.0


def level(pct, difference, thresholds=DEFAULTS):
    if not difference:
        return "Balanced"
    if abs(difference) < 10:
        return "Minor"
    n = abs(pct)
    orange, red = thresholds
    return (
        "Major"
        if n >= red
        else "Review" if n >= orange else "Minor" if n else "Balanced"
    )


def fmt_pct(n):
    return "0%" if not n else f"{n:+.3g}%"


def legend():
    chips = "".join(
        f'<span style="border:1px solid {BARS[label] if i else "#C8D6E2"};background:{color};color:{INK[label]}"><b>{label}</b></span>'
        for i, (label, color) in enumerate(COLORS.items())
    )
    return '<div class="severity"><strong>Rider Gap</strong>' + chips + "</div>"


def public_name(c):
    if "gfl" in c.lower().split("_"):
        return " ".join(
            "Genfare Link" if w.lower() == "gfl" else w.capitalize()
            for w in c.split("_")
        )
    return c


def public_frame(frame):
    data = frame.rename(columns=public_name).copy()
    for k in ("src", "present_in", "missing_in", "observed_sources"):
        if k in data:
            data[k] = data[k].str.replace("GFL", "Genfare Link", regex=False)
    return data


def label(c):
    if public_name(c) != c:
        return public_name(c)

    special = {
        "ts": "Transaction Time",
        "src": "Source",
        "lo": "Window Start",
        "hi": "Window End",
        "box": "Farebox",
        "gap_pct": "Gap %",
        "assignment_mismatches": "Assignment Mismatches",
        "kind": "Transaction Type",
        "gap_hint": "Finding",
        "seq": "Sequence",
        "service_day": "Service Date",
    }
    if c == "Accounted For":
        return c
    if c in special:
        return special[c]
    return " ".join(
        s.upper() if s.lower() in ("gfl", "gds", "ttp", "id") else s.capitalize()
        for s in c.split("_")
    )


def annotate(frame, thresholds=DEFAULTS):
    delta = next((k for k in ("difference", "Difference") if k in frame), None)
    if delta and "GFL" in frame and "GDS" in frame:
        rates = [percent(a, b) for a, b in zip(frame.GFL, frame.GDS)]
    elif {"gap_hint", "present_in", "riders"} <= set(frame):
        rates = [
            (100 if side == "GFL" else -100) if n else 0
            for side, n in zip(frame.present_in, frame.riders)
        ]
    else:
        return frame
    data = frame.copy()
    data["gap_pct"] = rates
    gaps = data[delta or "riders"]
    data["Priority"] = [level(x, n, thresholds) for x, n in zip(rates, gaps)]
    if delta:
        cols = list(data.columns)
        for key in (delta, "gap_pct"):
            cols.remove(key)
        i = cols.index("GDS") + 1
        data = data[cols[:i] + [delta, "gap_pct"] + cols[i:]]
    return data


def display(frame, thresholds=DEFAULTS):
    data = public_frame(annotate(frame, thresholds))
    if "Priority" not in data or data.empty:
        return data
    categories = data["Priority"]

    def paint(d):
        # Leave reconciled rows unfilled and preserve the editable checkbox.
        color = categories.map(
            lambda x: (
                ""
                if x == "Balanced"
                else f"background-color: {COLORS[x]}; color: {INK[x]}"
            )
        )
        return pd.DataFrame(
            {c: color if c != "Accounted For" else "" for c in d.columns}, index=d.index
        )

    formats = {
        k: "{:,.0f}"
        for k in [
            "Genfare Link",
            "GDS",
            "Unpaired Genfare Link",
            "unpaired_gds",
            "assignment_mismatches",
            "riders",
        ]
        if k in data
    }
    for k in ["difference", "Difference"]:
        if k in data:
            formats[k] = lambda x: f"{int(x):+,}" if x else "0"
    formats["gap_pct"] = fmt_pct
    return data.style.apply(paint, axis=None).format(formats)
