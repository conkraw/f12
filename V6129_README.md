# PICU Handoff 6.129

## PT/OT in the schedule

The AH Active Orders report now supplies physical and occupational therapy
orders to the Lab / Imaging Schedule. PT eval and treat produces PT, OT eval
and treat produces OT, and both produce PT/OT. The therapy entry follows the
labs and comes before CAPD screening.

Example:

```text
CXR QD, CBC QD, BMP Q24, Xa Level Q24, PT/OT, CAPD screening
```

The displayed therapy entry reflects the presence of an active therapy order.
The source's Until therapy completed wording does not become an invented
recurring visit frequency. Repeated orders produce one compact entry.

Only matching active therapy orders in the PT/OT categories count. Comments,
negative instructions, and unrelated mentions do not create therapy entries.
New AH imports replace prior therapy flags. Missing or rejected replacement
source does not retain an old therapy entry. Existing saved snapshots remain
readable through the optional therapy_orders field.

## Visual refresh

The app's lab cards now share a common height within each row. The fishbones
and first footer lines align, including when one CBC has more extra results
than its neighboring card. The PDF already used equal outer frames and now
has the same compact panel headers and softer borders.

Each card displays its existing title, identifying CBC latest/preceding
columns or BMP latest/preceding values per component. Space for these headers
comes from the existing card area. The PDF lab row does not become taller.

The handoff uses pale section headings, lighter frame borders, and thin rules
between subsections. The app's horizontal lab summaries have subtle shading
and more consistent padding. Clinical text stays dark, and existing red and
blue abnormal-result flags remain in place.

Medication rules, clinical section assignments, result selection, component
ordering, calculations, values, units, specimen labels, and dates are
preserved. The refresh does not combine results into a new same-draw panel or
remove individual result dates. Long values retain the existing wrapping
fallback. Print overflow continues onto another page without cropping.

## Install

Copy every file from PICU_Handoff_v6_129_Update.zip into the existing app
repository, preserving the templates and tests folders. Keep the current
Streamlit Secrets. Restart Streamlit and confirm Version 6.129.

Re-paste each current handoff's complete SmartPhrase, including AH, to add
PT/OT from the current order report. The visual changes apply to existing
saved handoffs automatically.

This cumulative package supports installed versions 6.120 through 6.128 and
includes the prior CXR-only schedule, Xa Level shorthand, SCD/TEDS display,
and CAPD audit updates. It has not been deployed to the running app.

See VALIDATION_LAYOUT_THERAPY_6129.txt and BUILD_MANIFEST_6129.json for the
checks and validation limits.
