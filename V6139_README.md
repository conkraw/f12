# PICU Handoff 6.139

## Recorded doses

Earlier versions retained Last Admin for continuous infusions but discarded it
for scheduled and PRN orders. The shorter display therefore showed only the
ordered dose. A missing dosing weight did not change that source dose.

This release retains one documented absolute amount, its timestamp, and its
administration status from an intermittent order's Last Admin column. A
weight-based order now has a separate recorded-administration line:

```text
HYDROmorphone 0.025 mg/kg ordered | IV | Q1H PRN
Last given: 0.125 mg [11/04/26 0915]
```

This is a synthetic display example, not dosing guidance. The two values come
from different source columns. The app does not infer a dosing weight or
calculate an administered amount from a weight, concentration, or pump rate.
The timestamp identifies a historical administration, not a new order.

## Display behavior

- Weight-based orders retain their ordered mg/kg value and show the separately
  recorded absolute administration, even when no weight is available.
  Scheduled mg/kg/day totals stay labeled as ordered daily totals, with their
  recorded intermittent administration shown separately.
- If an ordinary absolute order and its recorded administration differ, both
  values appear with ordered and Last given labels. Matching absolute amounts
  keep the compact single-line display. The timestamp remains in the editor.
- If a weight-based order has missing or unreadable Last Admin data, its given
  dose displays as UNK. A held, refused, missed, or not-given event displays its
  documented status rather than an administered amount.
- Calculated mg/kg annotations remain attached to the current ordered dose.
  They are not calculations of a different historical administration.
- Custom handoff wording remains authoritative. Editing the medication name,
  dose, route, or frequency clears the old imported administration. Re-pasting
  the complete medication table refreshes the evidence.

The changes apply to the handoff editor, plain text, HTML, individual PDFs,
and combined PDFs. Existing prepared-PDF signatures include the new data.
The separate Utilities progress-note generator keeps its existing order-based
format. One omitted or refused administration does not discontinue an order.

Drip and infusion concentrations, dose-rates, timestamps, pump-rate behavior,
and rendering are unchanged. Short scheduled/PRN labels, grouping, calculated
order-dose annotations, and PRN counts from 6.138 are retained.

## Installation

The update ZIP contains changes since 6.137, including the 6.138 display module.
It can be applied to either 6.137 or 6.138. Upload its application files to the
existing repository together, retaining the current Streamlit Secrets.

After Streamlit loads the update, confirm Version 6.139 and re-paste the full
medication table, including Last Admin. Older saved handoffs are readable but
do not contain the discarded intermittent administration values. Refresh any
other open app sessions before saving to the same shared archive.

## Verification

447 focused tests passed, including 123 new administration cases. They cover
parsing and validation, missing weights, differing order
and administered doses, nongiven events, ordinary compact labels, source
immutability, mappings, encrypted persistence, replacement imports, editor
callbacks and pending edits, PDF cache invalidation, PRN counts, and unchanged
infusion output. The release also checks text, HTML, and PDF rendering with
synthetic records only. The synthetic PDF remained one page and its medication
column was visually checked.
