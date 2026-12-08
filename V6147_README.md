# PICU Handoff 6.147

## FiO2 display correction

The face-page reader now recognizes Epic's bracketed range followed by the
reported last value. For example, FiO2 (%): [60 %] 60 % prints 60% in the face
page. A line such as [30 %-60 %] 40 % prints the explicit trailing 40%.

Previously, the reader expected a single number, so the bracketed summary
became unknown and could hide a valid saved device FiO2. The correction reads
the saved summary directly. Existing handoffs can be printed again without
re-pasting or changing their stored values.

A range alone does not supply a last value. It can coexist with a usable saved
support setting without hiding that setting. The reader never uses a range
endpoint or average as the last value. Conflicting explicit latest values,
unreadable latest values and failed sources remain unknown.

This update also changes the face-page renderer version so print preparation
is refreshed after installation. The table layout remains the same.

## Expanded PICU Face Page

This cumulative package replaces the earlier 6.142 through 6.146 downloads.
Apply it directly to the installed 6.141 app. There is no need to install an
earlier package first.

The printed title remains PICU Face Page. The columns are:

| Column | Display |
| --- | --- |
| Room | Saved room label |
| Age | Compact recorded age, such as 4mo or 2y 4mo |
| Diagnosis | Explicit primary diagnosis, otherwise the first listed diagnosis |
| Resp support | Short mode names and selected settings |
| FiO2 | Latest explicitly identified observation or unambiguous recorded setting |
| Airway | Last reported ETT or trach size |
| CVL / Day | Central access type and day count together, such as PICC 12 ! |
| Foley d | Day count only |
| CAPD Order/Score | Order status and score together, such as Yes/4 |
| MRSA | Pos, Neg or another compact reported status |
| RVP | Short positive agent names or a documented panel result |
| PT/OT | PT/OT, PT, OT, No or ? from saved Active Orders |
| Daily CXR | Bold Yes for a documented daily chest X-ray order |

Respiratory support follows Diagnosis, and FiO2 follows respiratory support.
Daily CXR stays last. The combined CVL and CAPD fields save space while keeping
related information together. Existing CVL and CAPD alerts remain red with !.

## Respiratory display

PRVC and PC show the mode only. HFNC includes flow, such as HFNC 10L, with L/min
defined in the footer. BIPAP uses explicitly documented IPAP/EPAP, such as
BIPAP 12/6. CPAP includes its pressure. An explicit PS-CPAP setting keeps PS
labeled, such as CPAP PS8/P6, without converting PS into IPAP.

NAVA includes its level and PEEP, such as NAVA 1.5 P6. New NAVA NIV imports now
retain an explicitly supplied NAVA level and PEEP from the matching generic or
dedicated NAVA source. Older saved EPAP stays labeled E. A missing setting is
not filled from another mode. If an older import discarded the NAVA level,
re-paste the respiratory section to retain it.

Two saved current supports print on separate lines. Included historical mode
entries do not become a second current support. New imports with an unconfirmed
latest NIV mode are blocked from saving an older mode as current. Other supported families, such
as AVAPS and HFOV, keep their distinct short names.

FiO2 uses an included observation explicitly labeled Last or Latest, or the
explicit trailing value in a recognized Epic bracketed summary, when available. Otherwise, the saved support values and available observations
must agree. The records do not timestamp each FiO2 field, so conflicting
untimed values display ? instead of assigning an order. Missing values are
not converted to room air, and an unrecorded setting is not invented.

## Screening and therapy

MRSA uses the latest included eligible MRSADNA or MRSANPADM result. Clear
results become Pos or Neg. Pending and indeterminate results remain distinct.
Conflicting results without enough timing display ?.

RVP uses the newest eligible reported date and time cohort. Positive agents
use short names such as RSV, Rhino/entero, Flu A and PIV1. Unknown or manually
edited agent names remain intact. A whole-panel Neg requires an explicit
negative panel summary. One or several negative component assays alone do not
prove that the whole panel was negative. Older positive results do not return
when a newer cohort has been excluded.

PT/OT identifies saved active therapy orders. It does not report that a therapy
session occurred. A readable Active Orders list without those orders shows No.
Missing or failed Active Orders show ? and cannot revive an older order list.

Daily CXR uses the readable Active Orders snapshot first. Daily, QD and other
explicit daily equivalents produce Yes. Once, PRN and non-daily schedules do
not. Unclear schedules remain ?. An older recurring-order record can provide
positive evidence only when no Active Orders record has ever been supplied.
Occurrence counts do not define cadence or prove that an order expired.

## Layout and existing conventions

The delivered preview has 35 synthetic patients on one landscape Letter page
at 8.5-point text. The table measures its full content and chooses the largest
supported style that fits. Checks cover 25, 30 and 35 patients, including
multiple supports, wrapped diagnoses, multiple lines and screening results.
The PDF and HTML share the selected font and spacing.

The supported font range remains 7 to 9.5 points. Very long entries or an
unusually large census can continue onto another face page with repeated
headings. Clinical text and patient rows are not truncated. The supplied room
selection and order are preserved. The existing selection limit is 100 rooms.

A dash means not recorded. A question mark means unavailable or unclear.
CAPD zero remains 0. Central line insertion day is Day 1, using the existing
Eastern calendar convention. CVL day 10 or later and CAPD 9 or higher retain
their existing alerts. Removed and excluded device rows do not contribute.
Multiple central line types stay paired with their own day counts, including
when HTML day counts refresh at printing.

Age uses the saved age. Diagnosis uses the saved Diagnoses field before other
generated findings are added to the detailed handoff. Airway size prefers
included current records, then retained ETT history if no current airway is
present. Reported units are preserved. Depth and tube length are not sizes.

Print all automatically places the face page before the selected handoffs.
Individual-room downloads keep their existing format. The face page is rebuilt
at download time, while unchanged individual handoff pages can use the existing
cache. Changes to the new fields invalidate print preparation as expected.
Save, cancellation and CAPD audit checks remain in place.

## Install

Extract the ZIP and copy the runtime files into the existing app folder.
The four new files compared with 6.141 are safety_cover.py,
safety_cover_render.py, face_page_respiratory.py and face_page_screening.py.
Place them alongside app.py and replace the other matching runtime files.
Updated tests are in the tests folder.

Restart Streamlit and confirm Version 6.147. Use Print all and Print saved
handoffs (PDF) as usual. The face page is added automatically.

This is a source update package. It has not been deployed to the running app.
Saved device data work immediately. If an old import skipped a Broviac device
label or the NAVA NIV level, re-paste the relevant section once.

## Validation

All 218 face-page checks passed with 165 passing subtests and no failures.
This includes 72 respiratory, 30 screening and therapy, 69 data integration
and 47 print integration checks. The new regression cases reproduce the
reported Epic format through the existing source parsers and verify PDF,
HTML, cached printing, print preparation and source preservation.

The preview was rendered and visually reviewed. The checks cover source
selection, preserved values, combined alerts, compact layout, room association,
direct and cached PDF output, HTML refresh and print preparation. Browser
printing and a live Streamlit deployment were not performed in this environment.

One regression test has the same pre-existing failure verified in 6.141. It
expects a literal five-hyphen separator between ventilator details and
respiratory medications that the existing PDF does not print. Its assertion
was retained. That unrelated test was not rerun for this display-only fix.
The previous broad run is recorded separately in the manifest.

The baseline was verified against repository commit
0dded6cbfeccb2f57fda620434b9a89c251fd425 before these cumulative changes.
BUILD_MANIFEST_6147.json records the runtime files, validation and file hashes.
The package contains source, tests and release notes. No patient records are
included.
