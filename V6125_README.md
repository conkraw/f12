# PICU Handoff 6.125

## CAPD Audit

Select Audit in the sidebar, then click CAPD Audit. The report has these
columns, in order:

| Date | Patient census | Eligible for CAPD | CAPD documented | Compliance |
| --- | --- | --- | --- | --- |
| 12/01/2026 | 10 | 10 | 5 | 50.0% |

The row above is an illustration, not an actual stored audit. Choose a
reporting month or download its report as CSV. Refresh report loads records
from other sessions. An open report refreshes when this session finishes a
background audit save.

## When a day is recorded

The trigger is the successful Download all selected handoffs (PDF) action on
Print all, with every current nonblank handoff selected. The app uses noon
through 11:59 PM in America/New_York time, including the correct EST or EDT
offset. Each handoff counts as one patient even if it spans several PDF pages.

There is one saved row per date. A later successful full-census PM download
replaces the earlier snapshot for that date, so the latest PM download is the
day's final snapshot. The original print time is retained internally to stop
a delayed older save from overwriting a newer record.

Morning downloads, partial selections, individual room downloads, previews,
packet preparation, and page-count checks do not record an audit. A one-patient
census does qualify when its full list is downloaded from Print all.

The downloadable PDF is the event the app can observe. It cannot confirm that
a browser download completed or that paper reached a physical printer. If a
download is requested successfully and then printing is cancelled outside
the app, its daily snapshot remains until a later PM full-list download.

## Eligibility and compliance

All handoffs are eligible except those with either of these exclusions:

- Hospital Service is Ped Cardiothoracic Surgery or Peds Cardiothoracic Surgery.
  Matching ignores capitalization and extra whitespace.
- The SBS displayed on the handoff is -2 or -3. This includes a value labelled
  SBS target. It uses the same recording-date and invasive-mode display rules
  as the handoff, rather than reading a hidden or expired score.

A patient meeting both exclusions is excluded once. Missing service or missing
SBS does not create an exclusion. Other service names and diagnoses are not
used to guess the service.

CAPD documented counts eligible patients with an included, valid CAPD total
on the printed handoff. Zero is a documented score. Missing, hidden, invalid,
or failed CAPD imports do not count. CAPD has no source assessment timestamp
in the current data model, so this measures documentation present on the
printed handoff, not independently verified same-day assessment completion.

Compliance is documented eligible patients divided by eligible patients,
multiplied by 100. If 10 patients are all eligible and 5 have CAPD documented,
compliance is 50.0%. If 2 of the 10 are excluded and 5 of the remaining 8 have
CAPD documented, compliance is 62.5%. Zero eligible patients displays N/A.

## Performance and storage

The existing private storage connection and encryption key are used. No new
credentials are required. Audit data is separate from the patient archive,
so clearing the patient list leaves the audit history intact.

Only date, print time, census, eligible count, and documented count are saved.
Compliance is calculated from the counts. No names, room identifiers, source
text, service values, individual SBS values, or individual CAPD values are
stored in the audit.

Records are grouped in one encrypted file per month. A synthetic month with
31 rows uses 4,772 bytes of encrypted content. Repository version history adds
storage when snapshots are updated.

The app reuses the captured print handoffs and does not render another PDF for
the audit. Background saving lets the PDF return without waiting for audit
storage. Routine handoff editing does not load audit history. History is read
when the report is opened or refreshed.

The app displays a save confirmation. A failed save remains visible and can
be retried from Audit while that session is open. Already accepted background
saves can finish during logout. An interrupted server process or an unsaved
failure is not represented as a successful audit.

## Install

Copy every file in PICU_Handoff_v6_125_Update.zip into the existing app
repository, preserving the templates and tests folders. The cumulative
package supports installations of 6.120 through 6.124.

Restart Streamlit and confirm Version 6.125. The current SmartPhrase should
include Hospital Service in section A, dated SBS in section K, and CAPD in
section Y. Existing missing-data rules remain in effect.

Use Print all, select the full census, prepare the packet, and download its
PDF during PM hours. The Audit section will then have the saved daily report.
Session-only testing does not save audit history.

See VALIDATION_CAPD_AUDIT_6125.txt and BUILD_MANIFEST_6125.json for verification
details. This package was tested with synthetic data and simulated storage.
It has not been deployed to the running Streamlit app.
