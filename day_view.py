"""Shared comparison columns. Pair identities match the engine's pairing window."""

COUNTS = """sum(if(src='GFL',riders,0))::bigint GFL,sum(if(src='GDS',riders,0))::bigint GDS"""


def comparison(report, condition, dims, times=False):
    observed = ",min(ts) first_event,max(ts) last_event" if times else ""
    clocks = (
        ",strftime(first_event,'%H:%M:%S') first_seen,strftime(last_event,'%H:%M:%S') last_seen"
        if times
        else ""
    )
    skip = "exclude(first_event,last_event)" if times else ""
    return report.frame(
        f"""
    with summary as (select {dims},{COUNTS},
      count(*) filter(where src='GFL' and not paired) unpaired_gfl,
      count(*) filter(where src='GDS' and not paired) unpaired_gds,
      count(distinct (garage,bus,ts,fare,seq)) filter(where paired and assignment) assignment_mismatches
      {observed}
      from results where {condition} group by all)
    select * {skip},GFL-GDS as difference {clocks}
    from summary order by (abs(GFL-GDS)>=10) desc, coalesce(abs(GFL-GDS)/nullif(greatest(GFL,GDS),0),0) desc,
    abs(GFL-GDS) desc,unpaired_gfl+unpaired_gds+assignment_mismatches desc,1"""
        + (
            ",2,3,4,5"
            if times
            else (
                ",2,3"
                if dims.endswith(",bus") and "service_day" in dims
                else ",2" if dims == "garage,bus" else ""
            )
        )
    )


def trips(report, condition):
    return comparison(report, condition, "garage,bus,route,run,trip", True)
