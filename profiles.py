"""Fare structure snapshots and date-bounded agency profiles."""

from datetime import datetime
import io, json, re
from pypdf import PdfReader

LABEL = r"KEY [A-Z0-9*#]+|TTP [0-9]+|PRESET"


def read_pdf(blob):
    pdf = PdfReader(io.BytesIO(blob))
    head = pdf.pages[0].extract_text().strip().splitlines()
    if len(head) < 3 or "FARE STRUCTURE REPORT" not in head[0].upper():
        raise ValueError("Expected a GDS Fare Structure Report.")
    match = re.fullmatch(r"(.+?)\s*\(VERSION\s+([^)]+)\)", head[1].strip(), re.I)
    if not match:
        raise ValueError("Missing agency or version on the report header.")
    agency, version = match.groups()
    garage = head[2].upper().removesuffix(" - " + agency.upper()).strip()
    fares = set()
    for page in reversed(pdf.pages):
        parts = []
        text = page.extract_text(
            visitor_text=lambda t, *args: parts.append(" ".join(t.upper().split()))
        )
        if "RIDERSHIP FARE STRUCTURE DEFINITION" in text.upper():
            fares.update(x for x in parts if re.fullmatch(LABEL, x))
        elif fares:
            break
    if not fares:
        raise ValueError(
            "Missing readable Ridership Fare Structure Definition. Supply the original text PDF."
        )
    return dict(
        agency=agency,
        garage=garage,
        version=version,
        fares=sorted(fares),
        start="",
        end="",
    )


def validate(profiles):
    if not profiles or len({p["agency"].upper() for p in profiles}) != 1:
        raise ValueError("Use fare structures for one agency at a time.")
    for p in profiles:
        if (
            not all(
                isinstance(p[k], str) and p[k].strip()
                for k in ["garage", "agency", "version"]
            )
            or not isinstance(p["fares"], list)
            or not p["fares"]
            or not all(re.fullmatch(LABEL, f) for f in p["fares"])
        ):
            raise ValueError("Invalid garage, version or fare in profile.")
        for k in ["start", "end"]:
            if p[k]:
                if not re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?", p[k]
                ):
                    raise ValueError(
                        "Use YYYY-MM-DD or YYYY-MM-DD HH:MM in local time."
                    )
                datetime.fromisoformat(p[k])
    return profiles


def resolve(profiles, garages, aliases, required=None):
    validate(profiles)
    clean = lambda x: re.sub("[^A-Z0-9]", "", x.upper())
    out = []
    for p in profiles:
        matches = [
            g
            for g in garages
            if any(
                clean(a)
                and (
                    clean(p["garage"]) == clean(a)
                    or (len(clean(a)) >= 4 and clean(p["garage"]).endswith(clean(a)))
                )
                for a in [g] + [a for a, b, *_ in aliases if b == g]
            )
        ]
        if len(matches) != 1:
            raise ValueError(
                f"Cannot uniquely match {p['garage']} to the uploaded garages. Check the agency and garage names or select only the applicable profiles."
            )
        out.append(dict(p, location=matches[0]))
    for g in garages:
        rows = [p for p in out if p["location"] == g]
        if not rows and (required is None or g in required):
            raise ValueError(f"Missing a fare structure for garage {g}.")
        if len(rows) > 1 and any(not p["start"] for p in rows):
            raise ValueError(
                f"Enter deployment starts for every version of garage {g}."
            )
        rows.sort(
            key=lambda p: (
                datetime.fromisoformat(p["start"]) if p["start"] else datetime.min
            )
        )
        for i, p in enumerate(rows):
            next_start = rows[i + 1]["start"] if i + 1 < len(rows) else ""
            p["end"] = p["end"] or next_start
            if p["end"] and (
                (
                    p["start"]
                    and datetime.fromisoformat(p["start"])
                    >= datetime.fromisoformat(p["end"])
                )
                or (
                    next_start
                    and datetime.fromisoformat(p["end"])
                    > datetime.fromisoformat(next_start)
                )
            ):
                raise ValueError(f"Overlapping or empty deployment intervals for {g}.")
    return out


def apply(r, profiles):
    q = r.db.execute
    garages = [
        x[0]
        for x in q(
            "select distinct garage from windows where garage<>'Unknown'"
        ).fetchall()
    ]
    if not garages:
        raise ValueError(
            "No shared garage and time window. Check both files for overlapping dates, matching bus IDs and location names."
        )
    known = [
        x[0]
        for x in q(
            "select distinct garage from mapped where garage<>'Unknown'"
        ).fetchall()
    ]
    r.configs = resolve(profiles, known, r.auto_garages, required=garages)
    q(
        "create table config(id integer,garage varchar,version varchar,lo timestamp,hi timestamp)"
    )
    q("create table enabled(id integer,fare varchar)")
    for i, p in enumerate(r.configs):
        q(
            "insert into config values (?,?,?,?,?)",
            [i, p["location"], p["version"], p["start"] or None, p["end"] or None],
        )
        r.db.executemany(
            "insert into enabled values (?,?)", [(i, f) for f in set(p["fares"])]
        )
    missing = q("""select w.garage,min(w.service_day) from windows w where
    (select coalesce(sum(epoch_us(least(w.hi+interval 1 microsecond,coalesce(c.hi,'infinity'::timestamp)))-epoch_us(greatest(w.lo,coalesce(c.lo,'-infinity'::timestamp)))),0)
    from config c where c.garage=w.garage and (c.lo is null or c.lo<=w.hi) and (c.hi is null or c.hi>w.lo))
    < epoch_us(w.hi)-epoch_us(w.lo)+1 group by 1""").fetchall()
    if missing:
        raise ValueError(
            "Missing configuration coverage starting at "
            + ", ".join(f"garage {g} on {d}" for g, d in missing)
        )
    q(
        """create view classified as select m.*,c.version,e.id is not null enabled from mapped m
    left join config c on m.garage=c.garage and (c.lo is null or m.ts>=c.lo) and (c.hi is null or m.ts<c.hi)
    left join enabled e on c.id=e.id and m.fare=e.fare"""
    )
    q(
        """create view rider_rows as select * replace(coalesce(riders,1) as riders) from classified
    where (src='GFL' and riders>0) or (src='GDS' and eligible and enabled and coalesce(riders,1)>0)"""
    )
