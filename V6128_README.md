# PICU Handoff 6.128

## Compact lab and imaging schedule

The Lab / Imaging Schedule is one comma-separated line, ordered as CXR,
labs, then CAPD screening. The Imaging: and Labs: prefixes are removed.
Only chest X-ray orders appear in the imaging portion. ECG, echo, and other
imaging orders are omitted. HEPARIN LOW MOLECULAR WEIGHT displays as Xa Level.

Example:

```text
CXR QD x 7 days, CBC QD, BMP Q24, VBG Q12, Mg QD, Xa Level Q24, CAPD screening
```

The section heading remains Lab / Imaging Schedule. Within each group, the
source order is preserved. Frequencies and durations still reflect the
imported order. CAPD screening has no printed frequency. Long schedules wrap
naturally in the available space, without forced breaks between groups.

The same format appears in the app, handoff preview, PDF, combined PDF, and
text export. Saved active-order data uses this format on the next render,
without requiring a new import solely for this display change.

This cumulative package includes the SCD/TEDS display, CAPD audit, and earlier
updates. See V6127_README.md for mechanical prophylaxis and V6126_README.md
for the active-order source and audit definitions.

## Install

Copy every file from PICU_Handoff_v6_128_Update.zip into the existing app
repository, preserving the templates and tests folders. Keep the current
Streamlit Secrets. Restart Streamlit and confirm Version 6.128.

This cumulative update supports installed versions 6.120 through 6.127.
The package has been verified locally and has not been deployed to the app.
See VALIDATION_COMPACT_SCHEDULE_6128.txt and BUILD_MANIFEST_6128.json.
