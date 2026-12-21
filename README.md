# Genfare Ridership Reconciler 5.1

## New in 5.1

Garage names are matched automatically to unpaired GDS locations using the same timestamp, bus, route and farebox. Each signature counts once. A mapping requires at least 10 unique signatures and five clock timestamps, with at least 95% agreement in both directions. Ambiguous locations remain separate. Check the mapping summary and use a manual override when necessary.

In Keys & TTPs, check Accounted for beside each known fare and click Reanalyze above the grid before switching tabs. The analysis excludes that entire fare from both sources for all garages and dates, even when sidebar filters are active. The original difference stays visible. Checked rows move to the bottom with their original totals. Uncheck and reanalyze to bring one back or choose Restore all. A new upload or reconciliation clears selections.

Reanalysis reuses existing matches and recalculates gap windows, date-shift evidence, fare mismatches, comparisons and exports. Coverage intervals, source counts and RouteSum references remain original. An exclusion records an investigation decision. It does not verify any fare configuration or change a source file.

## Run or deploy

Unzip into a clean working directory. For Railway, put the contents at the repository root including Dockerfile, railway.toml and .streamlit/config.toml. The Dockerfile starts Streamlit on the provided PORT. The health check is /_stcore/health. Keep the old commit available for rollback and validate the totals before switching users. No external database or API key is needed.

For local use with Python 3.12 run these commands from the extracted directory.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python -m streamlit run app.py
```

Use a private deployment with access control. There is no built-in sign-in. Uploaded files reach the server. Allow temporary disk for input copies, the per-session DuckDB database and spill files. DuckDB is configured for two threads and a 768 MB buffer limit per analysis. Process memory can exceed that limit, especially for uploads, CSV downloads or concurrent sessions. Clear analysis releases the database. Remove the uploaded files or close the session to release the original uploads.

## First run

1. Select reports for one agency in the same local time zone. Use the GFL Ridership tab for actual rider quantities. GFL Transaction Details supports an event comparison when there is no Ridership column. Avoid mixing these two formats in the same batch.
2. Add the corresponding GDS Transaction Detail files, including separate garages if needed. Run and Block are accepted. For shorter transfers, compress each system's CSVs separately into ZIP archives before uploading. CSV, TXT and gzip are also accepted. Supply optional RouteSum files separately.
3. Review garage aliases and candidate fare rules. Confirm full-day coverage only if both exports genuinely cover the whole day. Click Reconcile reports.
4. Start with Coverage. Confirm garage assignments, selected events, time windows and exclusions. Use the sidebar to narrow the comparison by date, daily clock range, garage, bus, route, run or fare.
5. Investigate one-sided fares under Keys & TTPs. Check bus activity and Date shifts before treating an unmatched event as lost. Transactions offers a preview and full CSV download. All exceptions includes suspected dates and bus gaps within scope. Unexplained only focuses on isolated unmatched events, possible fare mismatches and quantity differences. Use Date shifts for evidence outside shared windows.

## Reading the numbers

- The difference is always GFL minus GDS, with GDS as the percentage denominator. There are no adjusted totals or automated corrections.
- GFL Ridership is summed as exported. Each selected detail event is a candidate boarding worth one unit. The GDS selection defaults to 114, 115, 116, 118, 119, 143, 192, 193, 194 and 212. Transfer issuance, card issuance and dump keys are excluded by default. Confirm these rules with the agency, particularly short fares, transfers, mobile events, paired events and keys that do not increment ridership. The defaults cannot reproduce every fare structure. GFL detail key numbers 10–14 map to *, A–D and larger numbers fall back to Product TTP. Inspect Unclassified before drawing conclusions.
- RouteSum is a separate reported reference. The dated version is limited to shared dates within the selected date range. Its daily counts may cover different garages or hours. Undated reports are labeled Entire file. No RouteSum values are prorated or used to infer individual boardings.
- Missing locations are assigned only when the bus has a unique known garage overall or on that day. Ambiguous rows use Unknown. VIA_GC1 maps to 1 automatically. Use the mapping box to override names. Missing days or garages remain visible in Coverage.
- Each file contributes an observed first-to-last time interval per garage and calendar day, before event filtering. Overlapping intervals are merged and only the intersection between systems is compared. Internal gaps remain investigable. Silence at an edge is indistinguishable from a partial export without explicit coverage. Use confirmed full days only when appropriate. Time filters are inclusive through the selected minute. Coverage and Date shifts ignore sidebar filters.
- Overlapping files retain the maximum multiplicity of identical normalized events in any one file. Repeated swipes within one export are preserved. Without a universal transaction ID two distinct identical-looking rows split across files can collide.
- Pairing uses garage, bus, exact timestamp and fare with a sequence number for repeated events. Assignment changes are flagged separately. A unique residual pair at one bus and second can indicate a fare mismatch. Assignment fields on simultaneous identical fares can be ambiguous. The 30-minute gap view identifies one-sided candidate activity. It cannot prove equipment failure.
- Date shifts scan unmatched events even outside the intersection. The same garage, bus, route, fare, sequence and clock time must align on different dates within the configured offset, with a unique partner in each direction and at least three distinct matching times per bus and date pair. A positive offset means GDS is later. The default is seven days. Routine repeats can cause false positives. Sparse events, unknown fares, clock drift or dates missing from the uploads can hide real shifts. Export a wider interval around a suspected outage.
- The investigation CSV omits card identifiers, track data, driver identifiers and GPS. It still contains operational details. Follow agency data-sharing rules before using a third-party AI service. No data is sent to AI automatically.
