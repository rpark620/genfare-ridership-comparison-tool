"""Fare structure snapshots and full-period agency profiles."""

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
    return [
        {k: p[k] for k in ("agency", "garage", "version", "fares")} for p in profiles
    ]


def resolve(profiles, garages, aliases, required=None):
    profiles = validate(profiles)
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
        if len(rows) > 1:
            raise ValueError(
                f"Garage {g} has multiple fare structures. Supply one version for the full comparison."
            )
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
    q("create table config(id integer,garage varchar,version varchar)")
    q("create table enabled(id integer,fare varchar)")
    for i, p in enumerate(r.configs):
        q(
            "insert into config values (?,?,?)",
            [i, p["location"], p["version"]],
        )
        r.db.executemany(
            "insert into enabled values (?,?)", [(i, f) for f in set(p["fares"])]
        )
    q(
        """create view classified as select m.*,c.version,e.id is not null enabled from mapped m
    left join config c on m.garage=c.garage
    left join enabled e on c.id=e.id and m.fare=e.fare"""
    )
    q(
        """create view rider_rows as select * replace(coalesce(riders,1) as riders) from classified
    where (src='GFL' and riders>0) or (src='GDS' and eligible and enabled and coalesce(riders,1)>0)"""
    )
