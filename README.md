# Genfare Ridership Reconciler 5.4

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

Use one agency and one local time zone per analysis. All three inputs are required.

1. Export Genfare Link Raw Data from the Ridership tab with a rider count. GFL Transaction Details cannot supply this figure.
2. Upload GDS Transaction Detail. Multiple CSV or TXT exports can be combined. ZIP and gzip are supported for these two detail inputs. Use separate archives by system.
3. Export GDS RouteSum as CSV or comma-delimited TXT with all sections, the printed total and Search Criteria. Select explicit location IDs and preferably By Route-Date. By Route is supported for a whole reporting period. PDF is no longer accepted as a source of verified totals. Avoid custom filters. Multiple RouteSum files must have disjoint combinations of garage and date.
4. Confirm complete calendar days only if both detail exports actually cover full days. Then choose Reconcile reports. Without confirmation the source totals, configuration and observed event overlap are available. An aggregate RouteSum cannot be split into partial hours reliably.

## Interpreting results

- Overview compares reported GFL riders with RouteSum riders. Source totals include unmatched periods. Shared-period totals require all selected garages to have data in both systems on the relevant day. A By Route report is indivisible. RouteSum rows are checked against the printed total. The positive-route filter excludes unassigned and zero routes from the GFL comparison. Missing route rows are treated as zero for route breakdowns. Check overflow warnings and unassigned locations before drawing conclusions.
- Ridership configuration uses the entire period of each RouteSum. It compares key uses and reported key riders by route. A positive use count with zero riders suggests disabled ridership. Matching nonzero counts suggest enabled ridership. Differing counts warrant review. Unused keys remain unknown. These are observations about reports, not direct reads of configuration bits. The GFL comparison is withheld for incomplete periods. Key-level evidence can span more days than event investigation.
- The TTP model subtracts the reported key and preset riders from each route's reported riders. It searches for a consistent zero or one rider per TTP use, minimizing summed absolute route errors. An exact solution is labeled inferred. Nonzero errors produce possible settings only. Ties remain unknown for disputed settings. The search gives up after 30,000 nodes or 300 active TTP columns. The model cannot establish causality, configuration changes, multi-rider events or missing sources. It never changes reported totals.
- Keys & TTPs uses the Legacy key and preset rider matrix when the entire reporting period is covered. Disabled keys show their actual zero. An inconsistent key retains its reported rider total. A missing count stays blank. The subtotal includes only fares with rider counts for both systems. With partial coverage, only supported detail from the shared window is available.
- TTP counts in these RouteSum exports do not contain rider settings. In Ridership configuration, check only TTPs verified against the agency configuration to count one rider per use for the whole period. Apply the selection separately for each report. No model suggestion is selected automatically. Verified TTP uses are included as configured riders. An overrun against a reported route total blocks the selection. Uncheck and apply to revoke. Reloading sources clears confirmations.
- Accounted for removes fares on both sides of the investigation. It does not enable a TTP. Restore all reverses exclusions, while retaining verified TTP settings. Overview always retains reported rider totals.
- Detailed matching uses explicit positive rider quantities where available. For GDS detail without rider counts, a Key or preset must show positive RouteSum riders equal to uses on that route. A TTP must have been verified manually. Transaction codes narrow the matching rows and never independently establish ridership. Non-dump fare records with codes 114, 115, 116, 118, 119, 143, 192, 193, 194 or 212 qualify for matching. Accepted records must add up to RouteSum uses for that route and fare, also by day when supplied. The app then allocates one rider per supported use. This assumes consistent one-rider behavior. The route-level check cannot prove the identity or configuration of a specific transaction. Failed groups are omitted from both sides of detail, so detail can omit the largest discrepancies. Check Coverage and the reported rider remainder. Do not interpret an empty bus or trip as proof of no service.
- Garage matching requires 10 unique same-time bus, route and farebox signatures across five timestamps, with 95% agreement in both directions. Garage labels such as VIA_GC1 map to 1. Missing locations use a unique bus assignment overall or per day. Ambiguous locations appear in Coverage. Manual overrides have been removed.
- Event matching uses garage, exact timestamp, bus, fare and sequence. Overlapping files retain maximum within-file multiplicity for identical normalized records. Without unique IDs some events may be indistinguishable. Shared windows use intersecting observed file intervals per day and garage unless full days are confirmed. A one-sided 30-minute window warrants investigation. It cannot prove an outage.
- Date shifts looks across the upload for unpaired events sharing clock time, garage, bus, route, fare and sequence. At least three distinct matching clock times and unambiguous partners within the selected offset are required. A positive offset means GDS is later. Dates are never rewritten. Clock drift, sparse activity or repeated schedules may cause errors.
- Transactions exports selected exceptions as CSV. After any reanalysis prepare a fresh export. Driver IDs, card details, GPS and track data are omitted. Operational details remain. Review your organization's rules before sharing.

Deploy the files together including rider_scope.py, day_view.py and reported.py. The previous legacy_routesum.py parser is no longer used.

## Daily chart and investigation in 5.4

Overview plots GFL minus RouteSum riders by day when By Route-Date and complete calendar days are available. With period-only reports or partial days, Overview plots the difference in supported rider quantities inside observed coverage, labeled as a partial comparison. Negative values are red. Positive values are teal. A date with zero difference can be opened via the row below the chart.

Select a bar or date to see its details. In Garage & bus gaps choose Bus and day for a single vehicle or Day to combine the vehicles in the current filters. The row selector opens the breakdown below the table without changing the sidebar date range. Select a trip to see just its records. Deselect it to return to the day. Close details to clear the selection. Overview uses the report scope. The bus view retains sidebar filters. Both investigations retain accounted-for exclusions.

Exceptions is the initial transaction view when flagged rows exist. Choose All rider records for matched records too. The transaction CSV contains only the displayed selection. A net rider difference can include assignment differences, fare coding differences or non-ridership activity. Verify totals against the reported scope before concluding that riders are missing.
