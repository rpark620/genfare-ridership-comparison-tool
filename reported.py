"""Validated RouteSum figures, distinct from candidate event matching."""

import csv, io, re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
from engine import quote


def _text(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        return data.decode("cp1252", errors="replace")


def infer(matrix, target):
    """Bounded binary least absolute error. Keep only values shared by every optimum."""
    m = np.asarray(matrix, dtype=np.int64)
    order = np.argsort(-m.sum(0))
    if not len(order) or len(order) > 300:
        return None
    a = m[:, order].T
    rem = np.vstack([a[::-1].cumsum(0)[::-1], np.zeros(len(target), dtype=int)])
    best = int(np.abs(target - rem[0]).sum())
    # A feasible greedy upper bound makes exact, high-dimensional reports cheap.
    left = np.asarray(target, dtype=np.int64)
    for i, col in enumerate(a):
        cost = lambda x: (np.maximum(-x, 0) + np.maximum(x - rem[i + 1], 0)).sum()
        if cost(left - col) <= cost(left):
            left = left - col
    best = min(best, int(np.abs(left).sum()))
    solutions = 0
    nodes = 0

    def search(i, need, mask):
        nonlocal nodes, best, solutions, common, possible, sample
        nodes += 1
        if nodes > 30000:
            raise TimeoutError
        if (np.maximum(-need, 0) + np.maximum(need - rem[i], 0)).sum() > best:
            return
        if i == len(order):
            score = int(np.abs(need).sum())
            if not solutions or score < best:
                solutions = 0
                common = possible = mask
                sample = need
                best = score
            solutions += 1
            common &= mask
            possible |= mask
            return
        search(i + 1, need - a[i], mask | (1 << int(order[i])))
        search(i + 1, need, mask)

    common = possible = 0
    sample = None
    try:
        search(0, np.asarray(target, dtype=np.int64), 0)
    except TimeoutError:
        return None
    return (
        [
            1 if common >> j & 1 else None if possible >> j & 1 else 0
            for j in range(len(order))
        ],
        best,
        solutions,
        sample,
    )


def number(x):
    return int((x.strip() or "0").replace(",", ""))


def day(x):
    for fmt in ("%m/%d/%Y", "%B %d, %Y", "%Y-%m-%d", "%A %B %d, %Y"):
        try:
            return datetime.strptime(x.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError("Unrecognized RouteSum date. Export By Route-Date as CSV or TXT.")


class Summary:
    def __init__(self, blob, name):
        self.name = name
        if not blob.strip():
            raise ValueError("Empty RouteSum file.")
        rows = [
            list(map(str.strip, r))
            for r in csv.reader(io.StringIO(_text(blob)))
            if r and any(c.strip() for c in r)
        ]
        for row in rows:
            if row == ["Token", "Ticket", "and Pass Count"]:
                row[:] = ["Token, Ticket, and Pass Count"]
        headers = {r[0].lower(): i for i, r in enumerate(rows)}

        def section(title):
            i = headers.get(title.lower())
            if i is None:
                return [], []
            end = next(
                (j for j in range(i + 2, len(rows)) if len(rows[j]) == 1), len(rows)
            )
            return rows[i + 1], rows[i + 2 : end]

        self.notes = []
        crit = {
            x[0].lower(): x[1]
            for x in rows[headers.get("search criteria:", len(rows)) + 1 :]
            if len(x) > 1
        }
        self.locations = set(re.findall(r"\d+", crit.get("location:", "")))
        if not self.locations:
            self.locations = {
                re.match(r"^(\d+)\s*-", x[0])[1]
                for x in rows
                if re.match(r"^(\d+)\s*-", x[0])
            }
        self.locations = {str(int(g)) for g in self.locations}
        if not self.locations:
            raise ValueError(
                "No location IDs found in RouteSum. Export with Search Criteria and explicit locations."
            )
        self.positive = bool(
            re.search(
                r"route\s*>\s*0", crit.get("filter:", "") + crit.get("route:", ""), re.I
            )
        )
        if crit.get("event overflow:"):
            self.notes.append(crit["event overflow:"])
        self.unsupported = [
            k
            for k, v in crit.items()
            if k
            in (
                "period:",
                "weekday:",
                "run:",
                "block:",
                "fareset:",
                "trip:",
                "bus:",
                "route:",
            )
            and v.lower() not in ("all", "all (route > 0)", "")
        ]
        if crit.get("filter:", "").lower() not in (
            "",
            "none",
            "route > 0",
            "route > 0; current revenue + ridership > 0",
        ):
            self.unsupported.append("Custom filter")
        h, body = section("Revenue and Ridership By Route")
        if "Ridership" not in h:
            raise ValueError("RouteSum must include Revenue and Ridership By Route.")
        ri = h.index("Ridership")
        self.dated = "Date" in h
        self.summary = Counter()
        printed = None
        for x in body:
            if x[0].upper() == "TOTAL":
                printed = number(x[ri])
                break
            if not x[0].isdigit():
                continue
            d = day(x[h.index("Date")]) if self.dated else None
            self.summary[d, str(int(x[0]))] += number(x[ri])
        self.total = sum(self.summary.values())
        if not self.summary or printed != self.total:
            raise ValueError(
                "RouteSum rows do not reconcile to the printed TOTAL. Check the export."
            )
        if self.dated:
            self.dates = {d for d, _ in self.summary}
        else:
            parts = rows[1][0].split(" - ")
            start, end = day(parts[0]), day(parts[-1])
            if not 0 <= (end - start).days <= 3660:
                raise ValueError("Check RouteSum period.")
            self.dates = {
                start + timedelta(days=i) for i in range((end - start).days + 1)
            }
        self.labels = {}

        self.usage = Counter()

        def matrix(title, ttp=False):
            head, records = section(title)
            if "Route" not in head:
                return {}
            idx = head.index("Route")
            cols = {}
            for j, label in enumerate(head):
                m = re.match(
                    r"^(TTP)\s*(\d+)\b" if ttp else r"^(Key)\s+([0-9A-D*]+)(?:\s|$)",
                    label,
                    re.I,
                )
                if m:
                    fare = m[1].upper() + " " + m[2].upper()
                elif not ttp and label.lower().startswith("preset"):
                    fare = "PRESET"
                else:
                    continue
                cols[j] = fare
                self.labels[fare] = label
            activity = Counter()
            v = {fare: Counter() for fare in cols.values()}
            totals = None
            for x in records:
                if x[0].upper() in ("GRAND TOTAL", "TOTAL"):
                    totals = x
                    continue
                if "TOTAL" in x[0].upper():
                    continue
                if len(x) <= idx:
                    continue
                shift = 1 if idx and not x[idx].isdigit() and len(x) > len(head) else 0
                if not x[idx + shift].isdigit():
                    continue
                route = str(int(x[idx + shift]))
                for j, f in cols.items():
                    qty = number(x[j + shift])
                    v[f][route] += qty
                    if qty and title != "Preset and Key Count with Riderships by Route":
                        date = (
                            str(day(x[head.index("Date") + shift]))
                            if "Date" in head
                            else ""
                        )
                        activity[date, route, f] += qty
            if totals is None or any(
                sum(v[f].values()) != number(totals[j]) for j, f in cols.items()
            ):
                self.notes.append(
                    title + " failed the printed total check. Inference withheld."
                )
                return {}
            self.usage.update(activity)
            return v

        presses = matrix("Key Count By Route")
        riders = matrix("Preset and Key Count with Riderships by Route")
        ttps = matrix("Token, Ticket, and Pass Count", True)
        self.key_uses = presses
        self.key_riders = riders
        self.config = []
        self.fit = None
        self.residuals = pd.DataFrame()
        for f in dict.fromkeys([*presses, *riders]):
            a = sum(presses[f].values()) if f in presses else None
            b = sum(riders[f].values()) if f in riders else None
            status = "Unknown"
            if a is not None and b is not None:
                if a and not b:
                    status = "Disabled"
                elif a or b:
                    status = "Enabled" if presses[f] == riders[f] else "Inconsistent"
            self.config.append((f, self.labels[f], a, b, status))
        routes = Counter()
        for (_, route), n in self.summary.items():
            routes[route] += n
        ids = sorted(
            set(routes).union(*(set(v) for v in [*riders.values(), *ttps.values()]))
        )
        active = [f for f in ttps if sum(ttps[f].values()) > 0]
        flags = {}
        self.key_total = (
            sum(sum(x.values()) for x in riders.values()) if riders else None
        )
        self.ttp_total = sum(sum(x.values()) for x in ttps.values()) if ttps else None
        if riders and active:
            target = [routes[k] - sum(v[k] for v in riders.values()) for k in ids]
            fit = infer([[ttps[f][k] for f in active] for k in ids], target)
            if fit:
                mask, error, solutions, delta = fit
                self.fit = (error, solutions, len(ids))
                self.residuals = pd.DataFrame(
                    {
                        "Route": ids,
                        "Reported": [routes[k] for k in ids],
                        "After keys": target,
                        "Unexplained": delta,
                    }
                )
                for f, v in zip(active, mask):
                    if v is not None:
                        flags[f] = ("Possible " if error else "Inferred ") + (
                            "enabled" if v else "disabled"
                        )
            else:
                self.notes.append(
                    "TTP model exceeded its search limit. No settings inferred."
                )
        for f, v in ttps.items():
            self.config.append(
                (f, self.labels[f], sum(v.values()), None, flags.get(f, "Unknown"))
            )
        self.config = pd.DataFrame(
            self.config,
            columns=["Fare", "Description", "Uses", "Legacy riders", "Legacy evidence"],
        )
        if not self.config.empty:
            self.config["Legacy riders"] = self.config["Legacy riders"].astype("Int64")
        if not riders:
            self.notes.append(
                "No validated Key ridership matrix. Key and TTP settings cannot be established."
            )
        self.key_routes = pd.DataFrame(
            [
                (k, f, presses[f][k], riders[f][k])
                for f in presses
                if f in riders
                for k in ids
                if presses[f][k] or riders[f][k]
            ],
            columns=["Route", "Fare", "Uses", "Legacy riders"],
        )

    def align(self, r, full):
        loc = ",".join(quote(x) for x in sorted(self.locations))
        dates = ",".join(quote(x) for x in sorted(self.dates))
        rule = " and try_cast(route as bigint)>0" if self.positive else ""
        self.predicate = (
            f"(garage in ({loc}) and service_day in ({dates}){rule})"
            if not self.unsupported
            else "false"
        )
        covered = {
            (g, d)
            for g, d in r.db.execute(
                "select garage,service_day from windows"
            ).fetchall()
        }
        usable = {
            d for d in self.dates if all((g, d) in covered for g in self.locations)
        }
        if (not self.dated and usable != self.dates) or self.unsupported:
            usable = set()
        self.usable = usable
        self.confirmed = full
        self.comparison = pd.DataFrame()
        self.gfl = {}
        self.skipped = len(self.dates - usable)
        if not usable:
            return
        shared = ",".join(quote(d) for d in sorted(usable))
        clause = f"src='GFL' and garage in ({loc}) and service_day in ({shared})"
        self.removed = r.db.execute(
            f"select coalesce(sum(riders),0) from mapped where {clause} and not coalesce({self.predicate},false)"
        ).fetchone()[0]
        clause += rule
        summary = Counter(
            {
                (str(d) if d else "Full period", k): v
                for (d, k), v in self.summary.items()
                if not d or d in usable
            }
        )
        gfl = Counter()
        for d, k, n in r.db.execute(
            f"select service_day,route,sum(riders) from mapped where {clause} group by all"
        ).fetchall():
            gfl[
                str(d) if self.dated else "Full period",
                str(int(k)) if k.isdigit() else k or "Unset",
            ] += n
        self.comparison = pd.DataFrame(
            [
                (d, k, gfl[d, k], summary[d, k], gfl[d, k] - summary[d, k])
                for d, k in sorted(set(summary) | set(gfl))
            ],
            columns=["Period", "Route", "GFL", "GDS", "Difference"],
        )
        if usable == self.dates:
            self.gfl = dict(
                r.db.execute(
                    f"select fare,sum(riders) from mapped where {clause} group by all"
                ).fetchall()
            )
            if len(self.config):
                missing = set(self.gfl) - set(self.config.Fare)
                for fare in sorted(missing):
                    self.config.loc[len(self.config)] = [
                        fare,
                        "Missing from RouteSum",
                        None,
                        None,
                        "Unknown",
                    ]
                self.config["GFL riders"] = self.config.Fare.map(
                    lambda x: self.gfl.get(x, 0)
                )

                def issue(row):
                    s = row["Legacy evidence"]
                    n = row["GFL riders"]
                    if row["Description"] == "Missing from RouteSum":
                        return "Check GFL-only identifier"
                    if "disabled" in s.lower() and n:
                        return "GFL riders on a likely disabled fare"
                    if "enabled" in s.lower() and not n:
                        return "Check missing GFL fare or mapping"
                    if pd.notna(row["Legacy riders"]) and row["Legacy riders"] != n:
                        return "Counts differ"
                    return ""

                self.config["Review"] = self.config.apply(issue, axis=1)
