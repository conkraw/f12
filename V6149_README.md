# PICU Handoff 6.149

## What changed

A recorded Foley without a usable insertion date now prints Day unk in the
Foley Day column. A known insertion date still produces a numeric day count,
with the insertion day counted as Day 1. A failed device source is still
unknown, and an empty device inventory still displays a dash.

RVP now shows Neg when all reported results in the newest eligible cohort are
explicitly negative and included. The Epic export can supply individual
Not Detected results without a separate panel-summary row. These saved results
now summarize correctly. Neg describes the reported results, not an assumed
list of unreported assays. Positive names, pending results, conflicting results,
excluded rows, and failed imports retain their existing handling. A source with
no results remains a dash.

The Active Orders importer now accepts Scheduling Instructions beneath orders.
It treats that text like an order comment. Previously this field could reject
the entire AH section, leaving PT/OT and Daily CXR unknown. Actual PT and OT
orders are now retained, and a successfully imported report with no daily chest
X-ray order displays No. Instruction text does not create orders. Required
schedule fields and active-status checks remain enforced.

The twelve-column PICU Face Page, FiO2 correction, Foley Day header, and unbroken
Order/Score header remain included. Daily CXR remains the last column.

## Install and refresh

This is a cumulative source update for the existing version 6.141 or later app.
It includes the prior face-page changes and is not a standalone application.

Extract the ZIP and copy all runtime Python files into the app folder,
replacing matching files. Keep active_orders.py, safety_cover.py,
safety_cover_render.py, face_page_respiratory.py, and face_page_screening.py
alongside app.py. The tests folder contains source regression tests.

Restart Streamlit and confirm Version 6.149. Re-paste the current handoff for
any room whose Active Orders section previously failed. That report must be
imported again because its order data was not saved. Existing saved RVP results
and Foley entries use the new
display automatically. Prepare and print the handoffs again after refreshing.

This package has not been installed in the running app.

## Validation

All 109 focused tests passed through Python's unittest runner: 69 face-page
data tests, 35 screening tests, and 5 Active Orders scheduling tests. The new
order tests include multiline and inline instructions, instruction text that
mentions CXR or therapy without ordering them, and missing or invalid orders.

All three supplied paste formats were replayed through the actual importer,
saved-model path, JSON round trip, and model validation. The corrected cells
matched in the face-page data, HTML, and PDF. The missing Foley date displayed
Day unk. Both negative RVP reports displayed Neg. The affected Active Orders
report displayed PT/OT and Daily CXR No, with its prior AH warning cleared.
Rendering did not change the saved records.

Synthetic lists of 1, 16, 25, and 35 patients fit on one landscape Letter page.
The 35-patient preview uses 9-point body text and was visually reviewed.
Large lists or unusually long entries can still continue to another page.

The full pytest suite was not rerun because pytest is unavailable in this
environment. Browser printing and a live Streamlit deployment were not tested.
No new dependencies are required. No patient paste content or records are
included in this package. BUILD_MANIFEST_6149.json lists files and hashes.
