# PICU Handoff 6.127

## Mechanical DVT prophylaxis from AH

The active Nursing orders in the AH Active Orders section now populate DVT
Prophylaxis in Heme using these labels:

| Active orders | Display |
| --- | --- |
| Apply sequential compression device only | SCD |
| TED stocking order only | TEDS |
| Both | SCD/TEDS |

The display supports common singular, plural, capitalization, and spacing
variants. Repeated orders produce one label. No device frequency is printed.
The shorthand appears under the existing DVT Prophylaxis heading with any
listed prophylaxis medications and Anti-Xa result. It uses the same grouping
in the handoff preview, PDF, combined PDF, and text export.

The source is the actual active Nursing order. Mentions in comments, other
order categories, or education and assessment entries do not add a device.
Negative instructions do not create a positive device flag. An unclear active
status or incomplete relevant source raises the existing AH import warning
and does not reuse the prior AH snapshot.

Pasting a new AH section replaces its prior device flags. If the new complete
report has neither order, neither device is displayed. A full replacement
SmartPhrase without AH does not retain devices from the previous handoff.
Existing saved handoffs without this new information remain readable.

## Included earlier updates

This cumulative package includes version 6.126's Lab / Imaging Schedule and
CAPD audit changes, along with the earlier updates. SCD and TEDS appear in
Heme and do not add entries to the bottom schedule. CAPD screening retains
its existing order-based display without a frequency. See V6126_README.md
for the schedule and audit definitions.

## Install

Copy every file from PICU_Handoff_v6_127_Update.zip into the existing app
repository, preserving the templates and tests folders. This cumulative
update supports installed versions 6.120 through 6.126. Keep the existing
Streamlit Secrets.

Restart Streamlit and confirm Version 6.127. Re-paste the full current
SmartPhrase for each handoff, including the AH Active IP Orders section.
Saved handoffs imported by an earlier version need a fresh AH import to
populate these devices.

The package has been verified locally. It has not been deployed to the running
app. See VALIDATION_MECHANICAL_DVT_6127.txt and BUILD_MANIFEST_6127.json for
verification details.
