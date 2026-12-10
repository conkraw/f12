# PICU Handoff v6.151

This update adds all 52 SmartPhrase names supplied for chronic diagnoses and tube status to the existing progress-note and attending-attestation generator.

## Upload instructions

1. Extract the ZIP and upload all seven top-level Python files into the same app folder that currently contains `app.py`. Replace the existing files and add the two new modules, `chronic_diagnoses.py` and `note_tube_status.py`.
2. Restart the app, open Utilities, choose the patient handoff, and click Generate note. The existing Edit included plans controls still let you add or remove plans before updating and downloading the note.

This package updates version 6.150. Your existing dependency files, templates and other app files remain part of the installation. No new dependencies or data migration are required.

Saved diagnoses and usable nursing snapshots can be recognized immediately when you generate a new note. One older parsing issue lost the GJ identity in the compound spelling `Gastrostomy-jejunostomy`. Re-paste that patient's current handoff if an older import has shortened that label to an ambiguous J-tube entry. New imports preserve the combined GJ identity.

## Diagnosis recognition

The app reads the saved Epic diagnosis list and your configured diagnosis destination. It recognizes the supplied diagnoses, supported aliases, spelling variants and bounded diagnostic abbreviations. Common Epic annotations such as `(CMS/HCC)` do not hide a trailing qualifier such as carrier or ruled out.

Established patient history can identify a persistent chronic condition. Family history, screening, carrier status, negation and planned procedures do not establish an automatic positive diagnosis. Uncertain matches appear in the existing review controls without being selected automatically. Conflicting positive and negative statements remain unselected for review.

All 52 added SmartPhrase names come exactly from your supplied list. The app continues to write the selected reference in your chosen format, such as `@ACKZASTHMA@` or `.ACKZASTHMA`. It does not invent or expand Epic phrase content. Existing manual phrase settings remain available.

`PICU_SmartPhrase_Mapping_v6_151.csv` contains every added diagnosis, its exact SmartPhrase, representative recognized wording and relevant selection context. These examples illustrate the recognizer and are not an exhaustive list of every accepted spelling.

## Nursing tube status

Current included U/V feeding-device rows, T feeding methods and active detailed X/AB enteral routes can supply GT/PEG or GJ/PEG-J status even when the problem list omits it. A known device or route does not require a known formula or rate. A current tube can still be recognized while the patient is NPO.

Removed, excluded, future, failed-import and superseded source rows do not establish a new status. Medication routes alone do not establish tube status. Contradictory named and selected feeding routes are left unresolved.

A combined GJ tube and its gastric port produce the GJ plan. Separate GT and NJ/J records do not become a GJ device. The default draft prefers the documented GJ plan when both general gastrostomy and GJ evidence appear. You can still choose either or both plans through the existing review controls.

## Clinical context and duplicate control

- Explicit ESRD takes precedence over the broader CKD plan in the default draft. Generic CKD, acute kidney injury or dialysis treatment alone does not establish ESRD.
- Chronic respiratory failure requires documented chronic or acute-on-chronic failure. Respiratory support alone does not establish chronic failure.
- Fontan and transplant status require completed/current status evidence. A planned procedure or candidate entry does not establish that status.
- Parenteral nutrition dependence requires explicit dependence or chronic/long-term PN documentation. Temporary ICU PN alone does not establish dependence.
- Repeated aliases and evidence from multiple sources produce one reference to the same SmartPhrase. Static encephalopathy and sickle cell anemia do not also add generic encephalopathy or anemia solely from the word inside the same diagnosis name. Separate supporting diagnoses or findings retain their existing behavior.

## Preserved behavior

The existing diagnosis review controls, manual selection and deselection, six-system plan ordering, viral grouping, text reference styles, Word templates and critical-care-time footer are preserved. Source diagnoses and nursing data are read without modification.

The note format version is updated so a draft created by an older version must be regenerated. The prior PCA and PICU Face Page implementation files remain unchanged by this update.

## Verification

64 focused unittest methods passed. These include all 52 automatic diagnosis paths, all 52 manual selections in both document types and reference styles, guarded aliases, nursing imports, saved-model roundtrips, deduplication, review controls and stale-draft invalidation.

Another 64 existing note scenarios were compared directly with version 6.150. Their generated engine output and Word document XML were identical. The original 25 Word templates were checked against the source revision. All 160 recovered or added Python files passed compilation.

The full pytest suite and native Streamlit widget tests were not run because pytest and Streamlit are not installed in the validation environment. The focused checks used the actual note generator, parsers, import functions and Word renderer. `VERIFICATION_6151.json` records the results.

## Source and references

Base repository: `conkraw/f11`, version 6.150, commit `c9cb6bc165e468a5ae37d2a5150277ea670c970d`.

Clinical alias references are listed in `chronic_diagnoses.py`. They support the diagnosis names. The exact Epic phrase identifiers are supplied by you, rather than independently queried from an Epic installation.

Representative references:

- [MedlinePlus: 22q11.2 deletion syndrome](https://medlineplus.gov/genetics/condition/22q112-deletion-syndrome/)
- [MedlinePlus: Cornelia de Lange syndrome](https://medlineplus.gov/genetics/condition/cornelia-de-lange-syndrome/)
- [MedlinePlus: Primary ciliary dyskinesia](https://medlineplus.gov/genetics/condition/primary-ciliary-dyskinesia/)
- [MedlinePlus: Sickle cell disease](https://medlineplus.gov/genetics/condition/sickle-cell-disease/)
- [NIDDK: Kidney failure and ESRD](https://www.niddk.nih.gov/health-information/kidney-disease/chronic-kidney-disease-ckd/what-if-my-kidneys-fail)

Prepared December 10, 2026.
