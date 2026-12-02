# PICU Handoff 6.126

## Lab and imaging schedule

The bottom Goals / Follow-up band is replaced with Lab / Imaging Schedule in
the handoff preview, PDF, combined PDF, and text export. The Labs/Imaging tab
shows the same current schedule.

The schedule is read from the Active Orders report between the paired
alternating AH dividers already present in your examples. Active Orders,
Active IP Orders, and Active Inpatient Orders headings are accepted.

Example display:

```text
Lab / Imaging Schedule
Labs: CBC QD, BMP QD, VBG Q12, Mg QD
Imaging: CXR QD x 7 days
CAPD screening
```

The parser includes laboratory tests, microbiology orders, point-of-care
gases, imaging, ECG, and echocardiography. Medication orders, unrelated nursing
orders, consults, and cardiac catheterization are excluded from this display.

Common test names use shorthand. Source schedules remain distinct:

| Epic schedule | Handoff display |
| --- | --- |
| Daily | QD |
| q12h | Q12 |
| Every other day | QOD |
| q Mon/Thurs | Mon/Thu |
| q week | Weekly |
| AM draw | AM draw |
| Once | x1 |
| STAT | STAT |

Explicit durations remain attached to the correct order. Seven Days displays
as x 7 days. Thirty Occurrences displays as x 30 draws for labs or x 30 studies
for imaging. Until Specified is omitted. These are the stated order durations
or counts, not a calculation of time or draws remaining. AM draw is not changed
to daily. Unknown test names and frequencies remain readable source text.

Identical repeated orders are shown once. Distinct schedules remain separate.
The schedule stays included when the PDF compacts or continues onto another
page. Old Goals / Follow-up content remains readable in existing saved records
but is no longer displayed on the handoff or offered as an editing section.

## CAPD screening orders

The active Nursing order Cornell Assessment of Pediatric Delirium adds the
line CAPD screening to the schedule. Its frequency and order comments are not
printed. A CAPD score elsewhere in the handoff does not create this order line.

A complete active-orders report without that order records an absent order.
A missing, rejected, or incomplete AH report records unknown order status and
does not reuse an old CAPD order. Re-pasting a complete SmartPhrase refreshes
the schedule and order status for that room.

## CAPD audit

The report now contains these columns:

| Column | Meaning |
| --- | --- |
| Date | Eastern date of the latest full-census PM PDF download |
| Patient census | Number of handoffs in that census |
| Eligible for CAPD | Census after the existing service and SBS exclusions |
| CAPD documented | Eligible handoffs with an included valid CAPD score |
| Nursing documentation compliance | Documented divided by eligible |
| Orders assessed | Eligible handoffs with a readable active-orders report |
| CAPD orders | Eligible handoffs with the active CAPD screening order |
| Physician order compliance | CAPD orders divided by eligible, when all eligible orders were assessed |

Ped/Peds Cardiothoracic Surgery and displayed SBS -2 or -3 remain excluded.
CAPD score zero counts as documented. Nursing documentation and order presence
are counted independently. Missing order data does not become a missing-order
failure. Physician order compliance shows N/A if any eligible handoff lacks a
readable active-orders report. Zero eligible patients also shows N/A.

Historical audit rows keep their existing nursing counts and show N/A for the
new order measures. Historical order status is not inferred.

The existing trigger is unchanged: a successful full-census Print all PDF
download from noon through 11:59 PM Eastern. A later qualifying download
replaces the same date's row. Morning prints, partial downloads, previews,
and individual-room downloads do not create an audit record.

This audit measures the score and order present on the printed handoff. The
source does not establish who entered the order or whether both daily CAPD
assessments were completed.

## Performance and saved data

Only two aggregate counts are added to each audit row. Names, room identifiers,
individual scores, order details, and source text are not stored in the audit.
The existing encryption, background save worker, and monthly files are reused.
A synthetic 31-day month with the new counts uses 6,180 encrypted bytes before
repository history overhead. No new credentials or runtime dependencies are
needed.

The handoff stores only selected diagnostic names, their stated schedules,
and a CAPD-order flag from AH. Free-text order comments and the full active
medication list are not retained in that snapshot. Existing handoff archives
and legacy audit rows remain readable by this update.

## Install

Copy every file from PICU_Handoff_v6_126_Update.zip into the existing app
repository, preserving the templates and tests folders. This is a cumulative
update for versions 6.120 through 6.125. Keep the existing Streamlit Secrets.

Restart Streamlit and confirm Version 6.126. Re-paste the complete SmartPhrase
for each current handoff, including the AH Active IP Orders section. Existing
saved handoffs cannot gain a current order schedule until that source is pasted.

The update package has been verified locally and has not been deployed to the
running Streamlit app. See VALIDATION_ACTIVE_ORDERS_6126.txt and
BUILD_MANIFEST_6126.json for verification details.
