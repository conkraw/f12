# PICU Handoff 6.148

## Face-page layout

The Diagnosis column has been removed from the PICU Face Page. Its space is
redistributed across the remaining columns. The Foley header is now Foley Day.
The CAPD header prints CAPD above Order/Score, with Order/Score on one complete
line. The HTML version also prevents that line from wrapping.

The twelve columns are Room, Age, Resp support, FiO2, Airway, CVL / Day,
Foley Day, CAPD Order/Score, MRSA, RVP, PT/OT and Daily CXR.

Individual patient handoffs still include their diagnoses. This change only
adjusts the face-page columns and headers. The saved records are not modified.
The v6.147 FiO2 correction remains included and continues to read the explicit
last value from Epic bracketed summaries.

The delivered example contains 35 synthetic patients on one landscape Letter
page at 9-point text. Checks at 1, 16, 25 and 35 patients verify the complete
Order/Score label and the Foley Day header. Very large lists or unusually long
fields can still continue onto additional pages without dropping content.

## Install

This cumulative package includes the earlier face-page changes and can be used
in place of the 6.142 through 6.147 downloads. It applies to the existing app
that was version 6.141 or later. It is not a standalone application.

Extract the ZIP and copy the runtime files into the existing app folder,
replacing matching files. The new face-page modules belong alongside app.py.
The tests folder contains the updated source tests for repositories that keep
them. Restart Streamlit and confirm Version 6.148, then prepare and print the
handoff packet again.

This is a source update package. It has not been deployed to the running app.

## Validation

The 69 existing data tests passed through Python's unittest runner. Direct PDF
and HTML checks verified all twelve columns, the unbroken Order/Score header,
Foley Day, the absence of Diagnosis from the face page, and retention of
Diagnosis in individual patient handoffs. The existing FiO2 60% regression,
source preservation, page bounds and long-cell continuation were checked.
The 35-patient PDF was rendered and visually reviewed.

The current environment does not include pytest, so the full pytest suite was
not rerun for this layout edit. The previously completed 6.147 validation is
recorded separately in the build manifest. No new dependencies are required.
Browser printing and a live Streamlit deployment were not performed here.

The installed 6.147 runtime was verified against repository commit
13fccb2482799ef4ed87a1e36bbe72731e76f2a8. All fourteen runtime files from the
previous cumulative package matched that repository snapshot byte for byte.
BUILD_MANIFEST_6148.json records this update's contents and file hashes.
No patient records are included.
