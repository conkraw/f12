# PICU Handoff 6.137

## Save and go to print

Use Save and go to print on the Handoff page when you finish making changes.
The button saves all open handoffs, selects the full current list, and opens
Print all. The PDF is prepared with a visible progress indicator. Then choose
Print saved handoffs (PDF), open the downloaded file, and print.

A failed save keeps you in Handoff with your edits available to correct or
retry. The normal Save handoff button remains available while you are working.

## Print saved handoffs

Go directly to Print all and choose Print saved handoffs (PDF) when you want
to print the handoffs already saved in the app. The PDF is created on demand.
You can do this after signing in, even when no packet has been prepared in
that session. Matching patient pages are reused when available.

Choose all rooms or a subset with Rooms to print. Print options contains the
page target and page-count check. Prepare PDF first (optional) remains
available beside the main print button if you want to see preparation progress.

The most recent save time stays visible. Expand Saved handoff times to see
each selected room's confirmed save time in Eastern time. The PDF also retains
its existing saved and prepared timestamps.

The print page uses confirmed saved handoffs. Open edits are still saved when
entering Print all. Existing checks for changed saved records, replaced
patients, census resets, and expired sessions run when the PDF is downloaded.
Use Reload saved archive to load another user's saved changes. If an open draft
conflicts with that saved version, review your edits and use Room actions >
Load saved handoff when you are ready to replace that room's draft.

## Morning CAPD audit

A successful full-census PDF download before noon Eastern continues to supply
that day's CAPD audit. Direct saved-handoff downloads follow the same rules.
Opening the page, saving, and preparing a packet do not record an audit.
Partial downloads and downloads at noon or later do not change the audit.

## Download recovery

After a download is blocked by changed shared data, a successful archive reload
allows downloads made from the newly loaded data. Previously cancelled
download callbacks remain cancelled. A failed reload keeps the block in place.

## Install

Extract PICU_Handoff_v6_137_Update.zip and copy all contents into the existing
conkraw/f12 repository, replacing corresponding files and preserving folders.
Keep the current Streamlit Secrets. Restart Streamlit and confirm Version 6.137.

This cumulative update includes the previous handoff, progress-note, Patient
Safety Check, and morning CAPD audit changes. It supports installed versions
6.120 through 6.136. This package has not been deployed to the running app.

## Verification

454 focused tests passed across the print, save, cache, callback, and CAPD audit
test runs. Two tests use native Streamlit controls to check direct entry and
Save and go to print navigation with pending edits. All test patients and
storage services are synthetic.

See VALIDATION_PRINT_WORKFLOW_6137.txt and BUILD_MANIFEST_6137.json for details.
