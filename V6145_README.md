# PICU Handoff 6.145

## Daily CXR column

Daily CXR is now the last column on the PICU Face Page, after CAPD Score.
A bold Yes identifies a documented daily chest X-ray order, including Daily
and QD schedules and their recognized daily equivalents. The column uses
reported orders as a prompt for review.

A readable Active Orders snapshot is authoritative. No means that this
snapshot contains no daily chest X-ray order and no ambiguous chest X-ray
schedule. Missing, unreadable or unclear information displays a question mark.
A prior recurring-order snapshot cannot override a supplied Active Orders
snapshot or restore information after a failed active-order import.

For older handoffs that have never received an Active Orders snapshot,
included recurring orders can provide explicit positive daily CXR evidence.
That older filtered source cannot establish a reliable No. Recurring QD and
QAM aliases are recognized during import so their documented schedules are
retained.

Frequency is separate from the number of occurrences. Once, PRN, alternate-day
or more-frequent schedules do not become daily orders. An occurrence count
alone does not establish a daily schedule or whether the order has expired.

## PICU Face Page

This package replaces the earlier 6.142, 6.143 and 6.144 downloads. It includes the
complete face-page update and can be applied directly to the installed 6.141
app. There is no need to install an earlier package first.

The printed title is PICU Face Page. Its ten columns appear in this exact order:

| Column | Display |
| --- | --- |
| Room | Saved room label |
| Age | Recorded age with compact units, such as 4mo or 2y 4mo |
| Primary diagnosis | Explicitly marked primary diagnosis, otherwise the first listed diagnosis |
| Airway size | Last reported ETT or trach size |
| CVL | Central access type, such as PICC, CVL or Broviac |
| CVL Day # | Day count, with a red ! at day 10 or later |
| Foley Days | Day count only |
| CAPD Order | Yes or No from the readable saved order snapshot |
| CAPD Score | Latest imported total, with a red ! at 9 or more |
| Daily CXR | Bold Yes for a documented daily chest X-ray order, otherwise No or ? |

The respiratory support column is removed from the face page to match the
requested column list. Respiratory support remains in the individual handoff.

## Compact layout

The face page uses landscape Letter paper with narrow margins, short headers,
compact rows and two short footer lines. Primary diagnosis receives the widest
column. The renderer measures the complete table and selects the largest font
and spacing that keep it on one page. It does not truncate diagnosis text or
patient rows.

The delivered preview contains 35 synthetic patients on one page at 9-point
text. Separate checks cover 25, 30 and 35 patient lists, including wrapped
diagnoses and multiple central lines. PDF and HTML use the same selected size
and spacing.

The supported font range is 7 to 9.5 points. An unusually large census or very
long entries can continue onto additional pages with repeated headings rather
than losing information or shrinking below that range. All selected rooms
remain included in their supplied order. The existing limit is 100 rooms.

## Data conventions

Age uses the saved current age. It does not substitute age at a BMI or head
circumference measurement, or advance age using the print date.

Primary diagnosis uses the saved Diagnoses field, before nutrition, growth or
viral findings are added to the detailed handoff. An explicit Primary or
Principal designation is preferred. Otherwise, the first listed diagnosis is
used, as stated in the footer. The app does not choose a diagnosis from
medications, laboratory results or rule-generated suggestions.

Airway size prefers included current airway records. When none is present,
retained ETT history can supply the last reported size. The documented units
are preserved. Secured depth and tube length are not treated as airway size.
The stored insertion date is not used to invent an assessment chronology.

Central types and their days remain aligned when multiple lines are present.
The insertion day is Day 1, using the existing Eastern calendar convention.
Removed lines and Foley catheters stay out of the overview. Excluded device
rows do not contribute.

A dash means the item is not recorded in the saved handoff. A question mark
means the source is unavailable or unclear. A missing CAPD order snapshot does
not become No, and a documented CAPD score of zero remains 0. A failed source
does not silently refresh retained data. The detailed handoff and saved
records retain their existing content.

## Printing

Print all automatically adds the PICU Face Page before the selected handoffs,
including when only one room is selected. Individual-room downloads keep their
existing format. There is no new checkbox or preparation step.

The overview is rebuilt at download time. Unchanged individual handoff pages
can still use the existing cache. Print-preparation page totals include the
face page, and the one-page or two-page target continues to apply to each
individual handoff. Existing save, cancellation and CAPD audit checks remain.

HTML line-day cells refresh at printing, including the alert at day 10. Missing
days keep their compact question-mark display.

## Install

Extract the ZIP and copy its runtime files into the existing app folder.
Add safety_cover.py and safety_cover_render.py alongside app.py if they have
not yet been installed. Replace the other matching runtime files. Tests are
included in a separate tests folder for repositories that maintain them.

Restart Streamlit and confirm Version 6.145. Use Print all and Print saved
handoffs (PDF) as usual.

This is a source update package. It has not been deployed to the running app.
Saved device data work immediately. If an earlier import skipped a device label
starting with Broviac, re-paste its device section once so that it can be stored.

## Validation

All 106 face-page checks passed. The focused regression run passed 551 tests
and 136 subtests, with the one pre-existing failure described below. File
hashes and validation details are recorded in BUILD_MANIFEST_6145.json. The
checks cover data selection, age and diagnosis extraction, daily chest X-ray order detection, compact
layout, selected-room order, preserved clinical values, direct and cached
PDF, HTML, printing and preparation, and CAPD audit behavior. The synthetic
35-patient preview was rendered and visually reviewed.

One test has a pre-existing failure in the original 6.141 source. It expects a
literal five-hyphen separator between ventilator details and respiratory
medications that the existing PDF does not print. The assertion was retained.
This package does not claim that the entire historical test suite passes.

The baseline was verified against repository commit
0dded6cbfeccb2f57fda620434b9a89c251fd425 before these cumulative changes. The
package contains only updated application files, tests, release notes and a
build manifest. No patient records are included.
