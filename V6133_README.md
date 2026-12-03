# PICU Handoff 6.133

## Progress note medication layout

Each system with no medications displays one left-aligned `None` line.

Populated systems use `Drips:`, `Scheduled:`, and `PRNs:` as applicable. Each
label occupies its own bold, left-aligned line. Every medication appears on
a separate left-aligned line below its label. Empty groups are omitted.
This layout applies to all progress note medication sections and the text
preview. The attending attestation retains its existing structure.

## Hypothyroidism plan

Documented hypothyroidism adds `ACKZHYPOTHYROIDISM` to the suggested plans in
the FEN/GI portion of the existing plan order. Matching diagnosis codes include
E02, E03 and its valid subcodes, and E89.0. Dotted and compact code forms are
recognized. Explicit diagnostic wording and the patient's own documented
history can also supply the reference.

Repeated evidence produces one reference. Family history, screening,
negated or resolved diagnoses, unrelated thyroid codes, thyroid laboratory
results alone, and medication alone do not automatically add this plan.
The reference remains available through the existing optional plan selections.

Code references:
https://www.cms.gov/icd10m/FY2027-nprm-v44-fullcode-cms/fullcode_cms/P1313.html
https://www.cms.gov/icd10m/FY2027-nprm-v44-fullcode-cms/fullcode_cms/P0264.html

## Critical care time in every note

Every generated progress note and attending attestation ends with
`@ACKZCRITICALCARETIME@`, or `.ACKZCRITICALCARETIME` when dot-phrase output is
selected. It appears once, after the selected diagnosis plans, including
when no optional plans are selected. The same rule applies to the Word
download and text preview. The app inserts the phrase reference without
supplying a time value.

The earlier ROS SmartList left-alignment correction is included.

## Install

Extract PICU_Handoff_v6_133_Update.zip and copy its contents into the existing
conkraw/f12 repository, replacing the corresponding files. Preserve the
templates and tests folders. Keep the current Streamlit Secrets. Restart
Streamlit and confirm Version 6.133, then generate a new note.

The package updates an installed version from 6.120 through 6.132. It includes
the earlier order-placement, Level of Care, medication, and note updates.
It is a cumulative update for the existing application. It is not a standalone
installation, and preparing this package does not deploy the running app.

## Verification

All 731 focused tests passed. Three synthetic Word documents were generated,
rendered, and visually reviewed across all 14 pages. Checks covered empty and
populated medication sections, alignment, separate group labels, both note
types, both phrase styles, diagnosis matching, footer placement, and the
existing note utility workflow.

See VALIDATION_NOTE_UPDATES_6133.txt and BUILD_MANIFEST_6133.json for details.
