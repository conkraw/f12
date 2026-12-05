# PICU Handoff 6.138

## Medication display

Ordinary scheduled and PRN doses use a shorter line:

```text
vecuronium 1.3 mg | IV | Q1H PRN
HYDROmorphone 0.024 mg/kg | IV | Q1H PRN
gabapentin 15 mg | Per NJ Tube | Q8H SCH
```

When the Dose field contains an independent active-drug amount, the display
omits concentrations and routine formulation words such as injection, solution,
suspension, tablet, and syringe. Recognized redundant brand aliases are also
omitted. Intravenous becomes IV and qNh intervals use QNH. Other routes and
frequency details remain as documented.

Continuous orders, titrated orders, rate-based doses, and explicit infusion
overrides retain their original display. The infusion renderer is unchanged.
A PRN product called an infusion syringe still uses the shorter PRN line.

The original order is retained for editing, mapping, calculations, and storage.
Custom wording, held and discontinued labels, sequence markers, unknown
qualifiers, release modifiers, ingredient names, PRN counts, and calculated
per-dose annotations are preserved. An absolute amount in the title that
differs from the Dose field remains visible with the separate Dose label.

Strength is retained when there is no independent active-drug amount, including
missing doses, mL-only doses, tablet/vial doses, and gram doses of creams,
ointments, gels, lotions, and pastes. No dose is calculated from a concentration.

The change applies to saved handoffs and new imports, including editor summaries,
text, HTML, individual PDFs, and combined PDFs. Medication groups and page
layout are unchanged. Existing rendered-content cache signatures pick up the
new labels automatically. No archive migration or dependency change is needed.

## Verification

404 focused tests passed, including 23 new medication-display cases. Checks
cover ordinary medication display, dose calculations, mappings,
PRN counts, infusion preservation, source immutability, and text/HTML/PDF output.
The synthetic preview remains one page and was visually inspected. A pre-existing
test in test_rooms_infusions.py expects an obsolete CAPD label. That same test
fails on the unchanged 6.137 baseline and is unrelated to this display change.
