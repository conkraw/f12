# PICU Handoff 6.136

## Morning CAPD audit

CAPD audit collection now uses successful full-census PDF downloads from
midnight through 11:59:59 a.m. Eastern. The latest qualifying morning download
supplies that date's record. There is still one record per date.

Downloads at noon or later do not create or replace an audit. Preparing a
packet, downloading an individual handoff, or downloading part of the census
also does not create an audit. Use Print all with every current handoff selected.

The audit continues to measure nursing CAPD documentation and physician CAPD
screening orders using the existing eligibility rules and printed handoff data.
The PDF, SBS eligibility, and audit snapshot use the same collection time.

## Existing records

Saved afternoon records remain readable in the report and CSV. They are not
converted into morning measurements or removed from prior dates. New writes
must contain a valid morning collection time. A morning record can replace a
legacy afternoon record for the same date while retaining one row for that day.

Later morning records take precedence over earlier morning records. The
existing encrypted storage, conflict checks, and failed-save retry workflow
remain in place. A morning record can finish saving or be retried after noon.

The Patient Safety Check page stays compact. Its Foley and CVC buttons continue
to show current device lists independently of the CAPD collection window.

## Install

Extract PICU_Handoff_v6_136_Update.zip and copy all contents into the existing
conkraw/f12 repository, replacing corresponding files while preserving the
templates and tests folders. Keep the current Streamlit Secrets. Restart
Streamlit and confirm Version 6.136.

The next successful full-census PDF download before noon Eastern will record
the morning audit. This is triggered by the download, without a scheduled
background collection.

This cumulative update supports installed versions 6.120 through 6.135.
It includes all previous note, patient safety, demographic, and handoff changes.
Preparing this package does not deploy the running app.

## Verification

All 258 focused tests passed. Checks cover midnight and noon boundaries, daylight saving time,
full-census download requirements, preservation of afternoon history,
encrypted storage, same-date migration, failed-save retries, and the
Patient Safety Check interface.

See VALIDATION_MORNING_AUDIT_6136.txt and BUILD_MANIFEST_6136.json for results.
