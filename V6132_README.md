# PICU Handoff 6.132

## Orders in their system sections

Neuro ends with a Neuro Care line containing the active PT, OT, or PT/OT orders
and CAPD screening when ordered. For example:

    Neuro Care: PT/OT, CAPD screening

The line follows the existing Neuro medication groups and notes. It omits
items that are not ordered and is absent when neither order type is present.
The recorded CAPD score remains in its existing position.

Respiratory ends with an Imaging line containing only CXR orders. Their
frequencies, durations, and view qualifiers are retained. For example:

    Imaging: CXR QD x 7 days

ECG, Echo, CT, and other imaging are excluded as before.

## Lab Schedule

The bottom handoff band and the corresponding app tab are called Lab Schedule.
They contain only lab orders. PT/OT, CAPD screening, and CXR are not repeated.
The lab order is CBC, BMP, CMP, Mg, Phos, liver panels, other chemistry,
coagulation, gases/lactate, drug levels, inflammatory or infectious tests,
then other tests alphabetically. Only ordered tests are shown.

Existing test labels, frequencies, and ordered durations are retained.
Different schedules for the same test remain separate. Exact duplicate rows
appear once. PT/INR remains a laboratory test. HEPARIN LOW MOLECULAR WEIGHT
continues to display as Xa Level. SCD/TEDS remains under Heme.

The same placement is used in the preview, Edit handoff, text export, individual
PDFs, and combined PDFs. Failed AH imports continue to hide unverified orders.
CAPD audit calculations and the saved order schema are unchanged.

## Install

Copy every file from PICU_Handoff_v6_132_Update.zip into the existing app
repository, preserving the templates and tests folders. Keep the current
Streamlit Secrets. Restart Streamlit and confirm Version 6.132.

Saved handoffs that already contain the order snapshots use the new layout
automatically. No new SmartPhrase fields are needed. Re-paste the complete
handoff when you want to refresh the orders from Epic.

This cumulative package includes the earlier Level of Care, lab layout,
PT/OT detection, active orders, and CAPD audit updates. It is an update for
the existing application, not a standalone installation.

The running Streamlit app has not been deployed by this package. See
VALIDATION_ORDER_SECTIONS_6132.txt and BUILD_MANIFEST_6132.json for validation.
