# PICU Handoff 6.141

## Install

This source update applies to version 6.140. Extract the ZIP and replace the
matching files in your existing app. Restart Streamlit and confirm Version
6.141. Existing saved medication records use the new display automatically.
Re-pasting is not required solely for this formatting update.

The package has not been deployed to the running app.

## Medication display

Scheduled and PRN medications no longer add a separate Last given line or its
timestamp. When a documented administration supplies the actual amount for a
weight-based order, both amounts stay in one compact entry:

```text
HYDROmorphone 0.144 mg (ordered 0.024 mg/kg) | IV | Q1H PRN
```

The example is synthetic. The absolute amount and ordered mg/kg value remain
separate source values. No weight or administered dose is inferred.

Matching absolute doses still appear once. If the administration differs from
the order, the ordered dose remains in parentheses. Any calculated mg/kg
annotation stays attached to that order. Missing administration data adds no
Last given: UNK placeholder. The documented order remains visible.

## Drips and IV fluids

The primary documented infusion rate now appears directly, without the Last
Admin rate label or its timestamp. Infusion concentrations and separate pump
rates retain their existing display. The same change applies to the separate
IV-fluid formatter, including its existing maintenance annotation.

```text
midazolam 50 mg/50 mL infusion
0.08 mg/kg/hr
Recorded rate: 1 mL/hr
Intravenous | Continuous
```

Documented nongiven or nonrunning events retain their dated status. Stopped,
held and paused infusions do not acquire an old pump rate. Full imported
administration details remain available in the medication editor.

## Scope and verification

The changes apply to the handoff medication summaries, text, HTML, individual
PDFs and combined PDFs. The separate Word progress-note formatter retains its
existing behavior. Source parsing, saved administration records and the 6.140
dosing-weight fix are preserved.

161 existing administration-parsing and per-kg calculation tests passed.
44 targeted synthetic checks passed across compact doses, missing evidence,
different ordered and administered amounts, daily dose totals, PRN counts,
custom wording, status handling, drips, IV fluids and the four export formats.
The exported source records remained unchanged. The individual synthetic PDF
was one page and the two-patient PDF was two pages. The medication columns were
visually reviewed. The new rendered content changes the prepared-PDF cache
signature, so the earlier format is not reused for affected handoffs.

Runtime source was verified against the current 6.140 repository before editing.
This package contains seven replacement runtime files and installation notes.
It contains no patient data or synthetic preview files. The running Streamlit
deployment was not tested.
