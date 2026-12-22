# Genfare Ridership Reconciler 6.4

## Start locally

1. Install 64-bit Python 3.12 with pip and the Windows launcher if using Windows. Extract the entire ZIP to a writable folder.
2. On Windows double-click Start-Windows.bat. On macOS run `bash Start-Mac.command` in Terminal from the extracted folder. On Linux use the same bash command.
3. The first start needs internet access to install dependencies into a private .venv. Allow a few minutes. Open http://localhost:8501 if a browser tab does not appear. Keep the terminal open. Press Ctrl+C to stop the server.
4. To reinstall after moving folders, remove only the generated .venv folder and relaunch. Keep enough free disk space for temporary copies and a DuckDB database. Large months can use several GB of disk and RAM.

The local launchers bind to loopback. Files are processed in the local Python process. New analysis clears the current workspace. A refresh can reset the session. Save exports and profiles before leaving. The optional Dockerfile and railway.toml are for separate deployments. The Docker entry point listens on all interfaces and includes no authentication. Use private access controls before hosting sensitive reports.

## First comparison

- Upload Genfare Link Ridership Raw Data CSV with actual rider quantities and GDS Transaction Detail CSV with Keys and TTPs. Multiple CSVs, zipped CSVs and gzip CSVs are supported. Overlapping files keep the greatest observed multiplicity of identical normalized rows. Avoid combining different report definitions.
- Add a searchable GDS Fare Structure Report PDF for each garage. Check each extracted list against the Ridership Fare Structure Definition, including the last item. Scans and unusual PDF layouts may require a fresh export. Use the same agency throughout. Garage names are matched using location labels and repeated matching timestamps, bus, route and device IDs. Ambiguous matches need better source data.
- Parallel testing assumes one unchanged configuration per garage. It applies to the full date range, including when a 6.0 JSON profile has stored dates. Multiple versions for a garage are rejected. If a fare structure did change, compare separate exports for each period.
- Save reusable configuration downloads a JSON profile containing labels, versions and fares. Next time upload it in place of those PDFs. Treat profiles as trusted input and retain original reports for audit.
- Optional RouteSum CSV or delimited TXT provides a separate reported comparison for supported full-day criteria. Transaction Total Riders and Ridership Reconciliation PDFs are not inputs.
- Default comparison intersects first and last observed timestamps by garage, file and calendar date. Quiet periods at the edges may be clipped. Check full calendar days only when both exports cover complete days. Entirely missing garage-days remain visible under Data Quality. No automatic timezone, clock or transit-day correction is performed.

## Reading The Colors

The daily chart shows the rider count difference. Each Gap % value uses the signed rider gap divided by the larger of the two rider totals, expressed as a percentage. With one side empty, the gap is ±100%. With both empty it is 0%. This keeps the scale symmetric. Gaps of 1–9 riders always stay Minor. Rows with gaps of 10 or more come first. Each group sorts by absolute percentage, then by rider count difference.

- White means zero rider difference. Gray means a nonzero gap below 0.10% or a single-digit difference.
- For differences of at least 10 riders, orange starts at 0.10% and red at 0.50%. These thresholds are fixed across agencies. Severity uses the unrounded magnitude.
- The chart and comparison tables use the same priority colors. Counts remain visible and CSV gap_percent is in percentage points. RouteSum uses the same percentages for its independent totals.
- Replica and Aptos are requested locally, with Calibri, Arial and system fallbacks. Fonts are not distributed.

## Interpreting Differences

Difference is Genfare Link minus reconstructed GDS. Positive values indicate more Genfare Link riders. An enabled fare identifies eligibility. Where GDS lacks a rider quantity the engine assigns one rider to each enabled, non-DMP record with code 114, 115, 116, 118, 119, 143, 192, 193, 194 or 212. This rule needs validation for other agencies, group fares, reversals and configuration changes. The configuration audit shows ignored event types. Genfare Link uses the reported rider quantity even if Legacy disables the fare.

Overview bars and rows open that day. Choose a bus or trip to narrow the investigation. Toggle Differences only off to inspect every transaction in scope. Sidebar filters operate on each source separately. Exact pairing uses garage, bus, second, fare and a repeat index. Assignment differences can occur in pairs with equal rider totals. Identical events in one second can be ambiguous. Unpaired Genfare Link and Unpaired GDS count records without a counterpart after pairing. Assignment Mismatches counts each matched pair with conflicting route, run, trip or driver once per group, even if several fields differ. A mismatch across two trips can appear in both trip rows. Use the daily count for the distinct daily total. Pairing occurs before sidebar filtering. A zero net difference can conceal offsetting gaps.

Keys & TTPs applies checked exclusions globally for the current analysis. Restore All reverses them. Clear filters resets only sidebar selections. RouteSum and source coverage stay independent. Date shifts flag repeated matching clock times across different dates for review. No finding changes a source timestamp. Review CSVs for sensitive information before sharing them.

## Validation

Run `python -m unittest -v` in the installed environment. Tests use synthetic records. For the November 2026 Long Beach exports with both Version 106 snapshots applied throughout and full shared days enabled, the reference results are 409,881 Genfare Link and 409,663 reconstructed GDS, a provisional +218. On November 13 bus 16014 shows 57 GDS riders on route 121, run 1201. No customer records or garage profiles are bundled.

## Trip IDs

Blank, Not Set and zero trip values are grouped as Trip 0 before matching and filtering. Nonzero identifiers stay distinct.
