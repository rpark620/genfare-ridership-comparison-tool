"""Session-local reconciliation. SQL identifiers come from validated column positions."""

import csv, gzip, re, shutil, tempfile, zipfile
from pathlib import Path
import duckdb
from rider_scope import rider_rows

CODES = "114,115,116,118,119,143,192,193,194,212"


def quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def items(s):
    return ",".join(quote(x.strip().upper()) for x in s.split(",") if x.strip()) or "''"


def unpack(files, folder):
    for i, f in enumerate(files):
        f.seek(0)
        if f.name.lower().endswith(".zip"):
            with zipfile.ZipFile(f) as z:
                members = [
                    m
                    for m in z.infolist()
                    if m.filename.lower().endswith((".csv", ".txt"))
                    and not m.filename.startswith("__MACOSX")
                ]
                if not members or sum(m.file_size for m in members) > 4 * 1024**3:
                    raise ValueError(
                        "A ZIP needs CSV or TXT files totaling at most 4 GB."
                    )
                for j, m in enumerate(members):
                    p = Path(folder) / f"{i}-{j}.csv"
                    with z.open(m) as src, p.open("wb") as out:
                        shutil.copyfileobj(src, out, 1024**2)
                    yield p
        else:
            p = Path(folder) / (
                str(i) + (".csv.gz" if f.name.lower().endswith(".gz") else ".csv")
            )
            with p.open("wb") as out:
                out.write(f.getbuffer())
            yield p


def schema(path, side):
    op = gzip.open if str(path).endswith(".gz") else open
    with op(path, "rt", encoding="utf-8-sig", errors="replace", newline="") as f:
        for i, row in enumerate(csv.reader(f)):
            if i > 100:
                break
            h = {
                re.sub("[^a-z0-9]", "", s.lower()): "c" + str(n)
                for n, s in enumerate(row)
            }
            if "route" in h or "routenumber" in h or "routeid" in h:
                if any(
                    k in h
                    for k in (
                        "datetime",
                        "transactiontime",
                        "transactiontimestamp",
                        "timestamp",
                    )
                ):
                    break
        else:
            i = 101
    if i > 100:
        raise ValueError(
            f"{side} file {Path(path).name} needs transaction time and route. Check the upload section."
        )

    def col(names, required=False):
        for n in names.split():
            if n in h:
                return f"coalesce(trim({h[n]}),'')"
        if required:
            raise ValueError(
                f"{side} file {Path(path).name} is missing {names.split()[0]}. Check the report type."
            )
        return "''"

    rid = col("ridership boardings riders")
    detail = rid == "''"
    if side == "GDS" and not any(
        x in h for x in ("transactiontype", "transactiontypes")
    ):
        raise ValueError("Upload GDS Transaction Detail in the second box.")
    if side == "GFL" and detail:
        raise ValueError(
            "Export Raw Data from the GFL Ridership tab. Transaction Details has no reported rider count."
        )
    fields = dict(
        stamp=col("datetime transactiontime transactiontimestamp timestamp", True),
        bus=col("bus busnumber busid", True),
        route=col("route routenumber routeid"),
        run=col("run runnumber block"),
        trip=col("trip tripnumber"),
        driver=col("driver driverid"),
        box=col("farebox fareboxid deviceid"),
        loc=col("location garage garageid"),
        product=col("product productname"),
        kind=col("transactiontype transactiontypes", detail),
        k=col("keys key"),
        t=col("ttp productttp"),
        combined=col("keyttp fareidentifier"),
        qty=rid,
    )
    if not any(
        x in h for x in ("keys", "key", "ttp", "productttp", "keyttp", "fareidentifier")
    ):
        raise ValueError(f"{side} needs a Key or TTP field.")
    return i, len(row), fields, detail


class Report:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = duckdb.connect(
            self.temp.name + "/report.db",
            config={"threads": 2, "memory_limit": "768MB"},
        )
        self.db.execute("set preserve_insertion_order=false")
        self.info = []
        self.estimated = {}

    def close(self):
        self.db.close()
        self.temp.cleanup()

    def frame(self, sql, args=()):
        return self.db.execute(sql, args).df()

    def build(
        self,
        gfl,
        gds,
        codes=CODES,
        summaries=(),
        full=False,
        days=7,
        progress=lambda *x: None,
    ):
        if not gfl or not gds:
            raise ValueError("Select both source systems.")
        q = self.db.execute
        garage = """case when upper(loc) in ('','NOT SET','UNKNOWN','N/A') then ''
          when regexp_matches(upper(loc),'(^[0-9]+$|GC[0-9]+$|^LOCATION [0-9]+$)') then
          cast(try_cast(regexp_extract(loc,'[0-9]+$') as bigint) as varchar) else upper(loc) end"""
        inputs = []
        for s, files in [("GFL", gfl), ("GDS", gds)]:
            for idx, p in enumerate(files):
                try:
                    inputs.append((s, p, schema(p, s)))
                except ValueError as e:
                    raise ValueError(f"{s} upload {idx+1}: {e}") from e
        for n, (s, p, (skip, width, fields, detail)) in enumerate(inputs):
            if s in self.estimated and self.estimated[s] != detail:
                raise ValueError(
                    "Use one report type per system. Mixing detail and ridership double counts activity."
                )
            self.estimated[s] = detail
            progress(
                0.08 + 0.42 * n / len(inputs),
                f"Reading {s} · file {n+1} of {len(inputs)}",
            )
            cols = ",".join(f"'c{i}':'VARCHAR'" for i in range(width))
            project = ",".join(f"{v} as {k}" for k, v in fields.items())
            q(f"""create or replace temp table stage as select {project}
             from read_csv({quote(p)},columns={{{cols}}},auto_detect=false,header=false,skip={skip+1},
             delim=',',quote='"',escape='"',null_padding=true,strict_mode=false)""")
            key = "upper(trim(regexp_replace(upper(combined),'^KEY *','')))"
            words = " ".join(
                f"when '{w}' then '{i}'"
                for i, w in enumerate(
                    "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE".split()
                )
            )
            rawkey = f"""case when upper(combined) like 'TTP%' then ''
             when combined<>'' then case {key} {words} else {key} end
             when '{s}'='GFL' and try_cast(k as integer) between 10 and 14 then
                substr('*ABCD',cast(k as integer)-9,1)
             when '{s}'='GFL' and try_cast(k as integer)>14 then ''
             when k in ('0','0.0') then '' else upper(k) end"""
            accept = (
                f"regexp_extract(kind,'^[0-9]+') in ({items(codes)}) and upper(k)<>'DMP'"
                if detail
                else "true"
            )
            amount = (
                "NULL::bigint"
                if detail
                else "case when regexp_full_match(qty,'[0-9]+([.]0+)?') then try_cast(qty as bigint) end"
            )
            q(f"""create or replace temp table parsed as
             with norm as (select *,{rawkey} ky,
              try_cast(case when upper(combined) like 'TTP%' then regexp_extract(combined,'[0-9]+') else t end as integer) tt,
              try_strptime(stamp,['%Y-%m-%d %H:%M:%S','%m/%d/%Y %H:%M:%S','%Y-%m-%d %H:%M:%S.%f','%m/%d/%Y %I:%M:%S %p','%m/%d/%Y %H:%M']) ts
             from stage where stamp<>''), tagged as (select *,
              case when ky in ('PRE','PRESET') then 'PRESET' when ky<>'' then 'KEY '||ky
              when tt>0 and tt<>255 then 'TTP '||tt else 'Unclassified' end fare from norm)
             select '{s}' src,{n} file_no,ts,coalesce({garage},'') garage,loc,bus,box,route,run,
              case when upper(trip)='NOT SET' then '' else trip end trip,driver,product,kind,fare,
              {amount} riders,
              ({accept}) eligible
             from tagged""")
            count, bad, used = q(
                f"select count(*),countif(ts is null or ({not detail} and riders is null)),countif(eligible) from parsed"
            ).fetchone()
            if bad:
                raise ValueError(
                    f"{s} file {n+1} has {bad} invalid timestamps or rider counts. Check its format."
                )
            if not count:
                raise ValueError(f"{s} file {n+1} has no dated transactions.")
            self.info.append(
                dict(Source=s, File=Path(p).name, Rows=count, Selected=used)
            )
            q(
                "create table raw as select * from parsed"
                if not n
                else "insert into raw select * from parsed"
            )
            q("drop table stage; drop table parsed")
        progress(0.51, "Checking overlapping files and garage assignments")
        self.auto_garages = []
        names = {
            side: {
                v[0]
                for v in q(
                    "select distinct garage from raw where src=? and garage<>''", [side]
                ).fetchall()
            }
            for side in ("GFL", "GDS")
        }
        left, right = names["GFL"], names["GDS"]
        if left - right and right - left:
            # Count a repeated same-second signature once. Reject ambiguous locations on either side.
            votes = q(
                """with signatures as (
              select ts,bus,route,box,min(garage) filter(src='GFL') gfl,min(garage) filter(src='GDS') gds
              from raw where garage<>'' and bus not in ('','0','Not Set') and route<>''
              group by ts,bus,route,box having count(distinct garage) filter(src='GFL')=1
                and count(distinct garage) filter(src='GDS')=1),
              votes as (select gfl,gds,count(*) n,count(distinct bus) buses,count(distinct ts) clocks from signatures group by all)
              select *,n/sum(n) over(partition by gfl) p,n/sum(n) over(partition by gds) r from votes order by n desc"""
            ).fetchall()
            for a, b, n, buses, clocks, pct, rev in votes:
                if a in right or b in left:
                    continue
                if n >= 10 and clocks >= 5 and min(pct, rev) >= 0.95:
                    self.auto_garages.append((a, b, n, buses))
        self.unresolved = sorted(left - right - {a for a, *_ in self.auto_garages})
        rules = " ".join(
            f"when garage={quote(a)} then {quote(b)}" for a, b, *_ in self.auto_garages
        )
        if rules:
            q(
                f"create view normalized as select * replace(case {rules} else garage end as garage) from raw"
            )
        else:
            q("create view normalized as from raw")
        q(
            """create table premap as with lookup as (
         select bus,min(garage) g from normalized where garage<>'' and bus not in ('','0')
         group by bus having count(distinct garage)=1)
         select u.* exclude(garage),coalesce(nullif(garage,''),g,gd,'Unknown') garage,
          garage='' and coalesce(g,gd) is not null inferred,ts::date service_day
         from normalized u left join lookup using(bus)
         left join (select bus,ts::date dt,min(garage) gd from normalized where garage<>'' and bus not in ('','0')
         group by bus,dt having count(distinct garage)=1) d on d.bus=u.bus and u.ts::date=d.dt"""
        )
        q(
            """create table spans as select src,garage,service_day,file_no,min(ts) first_seen,max(ts) last_seen,
        count(*) records,countif(inferred) inferred_rows from premap group by all"""
        )
        if len(inputs) > 2:
            q(
                """create table unique_rows as select * exclude(rn) from
            (select *,row_number() over(partition by src,file_no,ts,garage,bus,box,route,run,trip,driver,product,kind,fare,riders) rn from premap)
            qualify row_number() over(partition by src,ts,garage,bus,box,route,run,trip,driver,product,kind,fare,riders,rn order by file_no)=1"""
            )
        else:
            q("create view unique_rows as from premap")
        self.duplicates = q(
            "select (select count(*) from premap)-count(*) from unique_rows"
        ).fetchone()[0]
        q("create view mapped as from unique_rows")
        q("drop view normalized; drop table raw")
        self.unknown = q(
            "select count(*) from mapped where garage='Unknown'"
        ).fetchone()[0]
        bounds = (
            "a.service_day::timestamp lo, a.service_day+interval 1 day-interval 1 microsecond hi"
            if full
            else "greatest(a.first_seen,b.first_seen) lo,least(a.last_seen,b.last_seen) hi"
        )
        q(
            f"""create table windows as with intersections as (select distinct a.garage,a.service_day,{bounds}
        from spans a join spans b using(garage,service_day) where a.src='GFL' and b.src='GDS'),
        flags as (select *,if(lo>max(hi) over(partition by garage,service_day order by lo,hi rows between unbounded preceding and 1 preceding),1,0) flag from intersections where lo<=hi),
        blocks as (select *,sum(flag) over(partition by garage,service_day order by lo,hi) grp from flags)
        select garage,service_day,min(lo) lo,max(hi) hi from blocks group by garage,service_day,grp"""
        )
        self.summaries = summaries
        for summary in summaries:
            summary.align(self, full)
        self.total_gfl = q("select sum(riders) from mapped where src='GFL'").fetchone()[
            0
        ]
        self.days = days
        self.verified = {}
        self._build_riders(self.verified, progress)
        self.reanalyze([], progress)

    def verify_fares(self, verified):
        clean = {i: set(v) for i, v in verified.items()}
        for i, values in clean.items():
            if i not in range(len(self.summaries)) or not values <= {
                f for f in self.summaries[i].labels if f.startswith("TTP ")
            }:
                raise ValueError("Unrecognized TTP")
            s = self.summaries[i]
            if values:
                if s.key_total is None:
                    raise ValueError(
                        "RouteSum key riders are required to check this selection."
                    )
                remaining = {}
                for (_, route), n in s.summary.items():
                    remaining[route] = remaining.get(route, 0) + n
                for k in s.key_riders.values():
                    for route, n in k.items():
                        remaining[route] = remaining.get(route, 0) - n
                for (_, route, fare), n in s.usage.items():
                    if fare in values:
                        remaining[route] = remaining.get(route, 0) - n
                if any(n < 0 for n in remaining.values()):
                    raise ValueError(
                        "The selected TTPs and reported key riders exceed RouteSum ridership on at least one route. Check the selection."
                    )
        q = self.db.execute
        q("begin")
        try:
            self._build_riders(clean, lambda *args: None)
            self._pairs(self.excluded)
            self._diagnostics(lambda *args: None)
            q("commit")
        except Exception:
            q("rollback")
            raise
        self.verified = clean

    def _build_riders(self, verified, progress):
        q = self.db.execute
        rider_rows(self, verified)
        predicate = " or ".join(x.predicate for x in self.summaries) or "true"
        progress(0.63, "Pairing same-second events without reusing transactions")
        q(
            f"""create table events as select m.*,w.lo is not null and coalesce(({predicate}),false) covered,
          row_number() over(partition by m.garage,m.bus,m.ts,m.fare,m.src order by m.route,m.run,m.trip,m.driver,m.product,m.riders,m.file_no) seq
          from rider_rows m left join (select garage as wg,lo,hi from windows) w on m.garage=w.wg and m.ts between w.lo and w.hi"""
        )
        q(
            """create or replace table baseline as select *, count(*) over w=2 and bus not in ('','0') paired,
        max(route) over w<>min(route) over w or max(run) over w<>min(run) over w or
        max(coalesce(nullif(trip,''),'0')) over w<>min(coalesce(nullif(trip,''),'0')) over w or
        max(driver) over w<>min(driver) over w assignment,
        max(riders) over w<>min(riders) over w qty_diff
        from events window w as (partition by garage,bus,ts,fare,seq)"""
        )
        q("drop table events")

    def reanalyze(self, fares, progress=lambda *x: None):
        selection = frozenset(fares)
        if selection == getattr(self, "excluded", None):
            return
        q = self.db.execute
        q("begin")
        try:
            self._pairs(selection)
            self._diagnostics(progress)
            q("commit")
        except Exception:
            q("rollback")
            raise
        self.excluded = selection

    def _pairs(self, selection):
        q = self.db.execute
        clause = (
            " where fare not in (" + ",".join(quote(v) for v in sorted(selection)) + ")"
            if selection
            else ""
        )
        q("create or replace temp view pairs as select * from baseline" + clause)

    def _diagnostics(self, progress):
        q = self.db.execute
        days = self.days
        progress(0.79, "Checking for matching clock times on different GDS dates")
        q(
            """create or replace table shifts as with unmatched as (
          select garage,bus,route,fare,ts::time clocktime,service_day,src,seq from pairs
          where not paired and bus not in ('','0') and route<>'' and fare<>'Unclassified'),
        candidates as (select a.garage,a.bus,a.route,a.fare,a.seq,a.clocktime,a.service_day gfl_day,b.service_day gds_day
          from unmatched a join unmatched b using(garage,bus,route,fare,clocktime,seq)
          where a.src='GFL' and b.src='GDS' and abs(a.service_day-b.service_day) between 1 and ?
          qualify count(*) over(partition by a.garage,a.bus,a.route,a.fare,a.seq,a.clocktime,a.service_day)=1
          and count(*) over(partition by a.garage,a.bus,a.route,a.fare,a.seq,a.clocktime,b.service_day)=1)
          select * from candidates qualify count(distinct clocktime) over(partition by garage,bus,gfl_day,gds_day)>=3""",
            [days],
        )
        q("""create table preliminary as with possible as (
          select garage,bus,ts from pairs where not paired and bus not in ('','0')
          group by all having count(*)=2 and count(distinct src)=2), marks as (
         select *,gfl_day service_day,'GFL' src from shifts union all select *,gds_day,'GDS' from shifts),
        labeled as (select p.*,gfl_day,gds_day,case
         when gds_day is not null then 'Possible GDS date shift'
         when not paired and v.bus is not null then 'Possible fare mismatch'
         when not paired then 'Unmatched'
         when qty_diff then 'Rider count differs'
         when assignment then 'Assignment differs'
         else 'Matched' end status
         from pairs p left join possible v using(garage,bus,ts) left join marks m on p.garage=m.garage and p.bus=m.bus and p.route=m.route and p.fare=m.fare
         and p.seq=m.seq and p.ts::time=m.clocktime and p.service_day=m.service_day and p.src=m.src)
         select * from labeled""")

        q(
            """create or replace table gaps as with byday as (
            select garage,service_day,bus,count(distinct src) sources from preliminary where covered group by all),
            slots as (select garage,service_day,bus,time_bucket(interval '30 minutes',ts) slot,
            min(src) present,min(ts) first_event,max(ts) last_event,count(*) events,sum(riders)::bigint units,
            string_agg(distinct route,', ' order by route) routes,string_agg(distinct run,', ' order by run) runs,
            string_agg(distinct trip,', ' order by trip) trips
            from preliminary where covered group by all having count(distinct src)=1)
            select garage,service_day,bus,if(present='GDS','GFL','GDS') missing_in,
            if(sources=1,'Bus absent all shared day','One-sided 30 min') finding,
            slot,first_event,last_event,routes,runs,trips,events,units from slots join byday using(garage,service_day,bus)"""
        )
        q(
            """create or replace table results as select p.* exclude(status),g.finding gap_hint,
          case when p.status='Unmatched' and g.finding is not null then g.finding
          else p.status end status from preliminary p left join gaps g
          on p.covered and p.garage=g.garage and p.service_day=g.service_day and p.bus=g.bus
          and time_bucket(interval '30 minutes',p.ts)=g.slot"""
        )
        q("drop table preliminary")
        progress(0.98, "Preparing investigation views")
