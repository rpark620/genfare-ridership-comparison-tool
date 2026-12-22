# Genfare Ridership Reconciler 6.0

## Start locally

1. Install 64-bit Python 3.12 with pip and the Windows launcher if using Windows. Extract the entire ZIP to a writable folder.
2. On Windows double-click Start-Windows.bat. On macOS run `bash Start-Mac.command` in Terminal from the extracted folder. On Linux use the same bash command.
3. The first start needs internet access to install dependencies into a private .venv. Allow a few minutes. Open http://localhost:8501 if a browser tab does not appear. Keep the terminal open. Press Ctrl+C to stop the server.
4. To reinstall after moving folders, remove only the generated .venv folder and relaunch. Keep enough free disk space for temporary copies and a DuckDB database. Large months can use several GB of disk and RAM.

The local launchers bind to loopback. Files are processed in the local Python process. New analysis clears the current workspace. A refresh can reset the session. Save exports and profiles before leaving. The optional Dockerfile and railway.toml are for separate deployments. The Docker entry point listens on all interfaces and includes no authentication. Use private access controls before hosting sensitive reports.

## First comparison

- Upload GFL Ridership Raw Data CSV with actual rider quantities and GDS Transaction Detail CSV with Keys and TTPs. Multiple CSVs, zipped CSVs and gzip CSVs are supported. Overlapping files keep the greatest observed multiplicity of identical normalized rows. Avoid combining different report definitions.
- Add a searchable GDS Fare Structure Report PDF for every garage and applicable version. Check each extracted list against the Ridership Fare Structure Definition, including the last item. Scans and unusual PDF layouts may require a fresh export. Use the same agency throughout. Garage names are matched using location labels and repeated matching timestamps, bus, route and device IDs. Ambiguous matches need better source data.
- Use known deployment timestamps in local time. A date alone means midnight. The next deployment starts a new interval and ends the previous one unless you supply an earlier end. Gaps in shared coverage, overlapping periods and multiple versions without starts block analysis. A single undated PDF is provisional. Neither the printed effective date nor FS establishes deployment history. Verify agency, garage, version, and enabled fare list before relying on results.
- Save reusable configuration downloads a JSON profile containing labels, fares and dates. Next time upload it in place of those PDFs. Treat profiles as trusted input and retain original reports for audit.
- Optional RouteSum CSV or delimited TXT provides a separate reported comparison for supported full-day criteria. Transaction Total Riders and Ridership Reconciliation PDFs are not inputs.
- Default comparison intersects first and last observed timestamps by garage, file and calendar date. Quiet periods at the edges may be clipped. Check full calendar days only when both exports cover complete days. Entirely missing garage-days remain visible under Data quality. No automatic timezone, clock or transit-day correction is performed.

## Interpreting differences

Difference is GFL minus reconstructed GDS. Positive values indicate more GFL riders. An enabled fare identifies eligibility. Where GDS lacks a rider quantity the engine assigns one rider to each enabled, non-DMP record with code 114, 115, 116, 118, 119, 143, 192, 193, 194 or 212. This rule needs validation for other agencies, group fares, reversals and configuration changes. The configuration audit shows ignored event types. GFL uses the reported rider quantity even if Legacy disables the fare.

Overview bars and rows open that day. Choose a bus or trip to narrow the investigation. Toggle Differences only off to inspect every transaction in scope. Sidebar filters operate on each source separately. Exact pairing uses garage, bus, second, fare and a repeat index. Assignment differences can occur in pairs with equal rider totals. Identical events in one second can be ambiguous. Exceptions count source rows. A zero net difference can conceal offsetting gaps.

Keys & TTPs applies checked exclusions globally for the current analysis. Restore all reverses them. Clear filters resets only sidebar selections. RouteSum and source coverage stay independent. Date shifts flag repeated matching clock times across different dates for review. No finding changes a source timestamp. Review CSVs for sensitive information before sharing them.

## Validation

Run `python -m unittest -v` in the installed environment. Tests use synthetic records. For the November 2026 Long Beach exports with both Version 106 snapshots applied throughout and full shared days enabled, the reference results are 409,881 GFL and 409,663 reconstructed GDS, a provisional +218. On November 13 bus 16014 shows 57 GDS riders on route 121, run 1201. No customer records or garage profiles are bundled.
