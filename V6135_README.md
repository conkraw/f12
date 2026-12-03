# PICU Handoff 6.135

## Patient Safety Check

The workspace previously named Audit is now Patient Safety Check. It has
buttons for CAPD Audit, Foley Catheters, and CVC. The selected button is
highlighted and opens its report below.

The long CAPD explanations have been removed. The existing monthly CAPD
report, CSV download, compliance calculations, and afternoon recording
workflow remain available through CAPD Audit.

## Foley Catheters

This button lists each room with a current included Foley or urethral urinary
catheter. A room appears once. Explicitly suprapubic, external, condom,
intermittent, straight-catheter, and in-and-out devices are excluded.

## CVC

This button lists each current included central venous catheter, including
PICCs. The table shows Room, Line, Days, and Alert. Distinct lines in one room
have separate rows. Repeated entries for the same documented line are combined.

Days use the app's existing Eastern calendar convention, with insertion
counted as Day 1. An exclamation point appears at 10 days and remains present
on later days. Missing, invalid, or future insertion dates display Unknown.

## Current handoff data

The device lists use the loaded saved handoffs and current open drafts.
The newer draft takes precedence for its room. Opening a device list does
not load CAPD history or create an audit record. No additional stored patient
list is needed. Reopening a button refreshes the list and line-day counts.

Removed or excluded devices are omitted. Devices hidden after an unsuccessful
import are also omitted, with a short room-specific review message. The
lists use the recorded device inventory without inferring devices from
diagnoses, medication orders, or assessment text.

## Install

Extract PICU_Handoff_v6_135_Update.zip and copy all contents into the existing
conkraw/f12 repository, replacing the corresponding files. Include the new
patient_safety.py file and preserve the templates and tests folders. Keep
the current Streamlit Secrets. Restart Streamlit and confirm Version 6.135.

Open Patient Safety Check and choose CAPD Audit, Foley Catheters, or CVC.
An existing session on the old Audit page moves to the renamed workspace.

This cumulative update supports installed versions 6.120 through 6.134 and
includes the prior note, Level of Care, MRSA, layout, and order improvements.
It is an update for the existing app. Preparing the package does not deploy
the running app.

## Verification

All 194 focused tests passed, including eight tests using real Streamlit
widgets. Checks cover button selection, device lists, current draft
precedence, line days and alerts, missing dates, removed and excluded devices,
duplicate lines, source immutability, and the existing CAPD report and print
recording workflow.

See VALIDATION_PATIENT_SAFETY_6135.txt and BUILD_MANIFEST_6135.json for details.
