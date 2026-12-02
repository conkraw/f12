# PICU Handoff 6.130

## Simpler lab headings

Visible lab-card headings now read CBC and BMP. Latest column, preceding
column, and per-component qualifiers are removed from the displayed headers.
The dates beside each result remain visible. Underlying selection rules and
card metadata are preserved, along with the equal-height cards and shading.

## More room for devices

The bottom page-footer text shown in the supplied screenshot is removed from
the PDF and app handoff. The PDF now uses the former 18-point footer area for
clinical content while retaining its quarter-inch bottom margin.

Device and access text use a separate print style. Compact layouts use up to
7.5-point device text, bounded by the current clinical body size, instead of
the 6-point Other Medications style. Long device details continue to wrap and
print fully. The tested handoff remains one page with 7.5-point device text.

Medication mappings, lab routing, values, dates, flags, and clinical section
assignments are unchanged. The top print/save information remains in place.

## Install

Copy every file from PICU_Handoff_v6_130_Update.zip into the existing app
repository, preserving the templates and tests folders. Keep the current
Streamlit Secrets. Restart Streamlit and confirm Version 6.130.

These display changes apply to existing saved handoffs without re-pasting.
This cumulative update supports installed versions 6.120 through 6.129 and
includes the earlier PT/OT, CXR-only schedule, Xa Level, SCD/TEDS, and CAPD
audit changes. The package has not been deployed to the running app.

See VALIDATION_FOOTER_DEVICES_6130.txt and BUILD_MANIFEST_6130.json.
