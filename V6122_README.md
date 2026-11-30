# PICU Handoff 6.122

This release implements the pending handoff and note-generator changes collected through November 30, 2026. It includes the earlier 6.121 changes and adds automatic metabolic acidosis linking, a simpler BMP display and trends for the requested overdose laboratory components.

## Apply the update

Extract PICU_Handoff_v6_122_Update.zip and copy every included file into the existing 6.120 or 6.121 app repository, preserving the folder structure. The ZIP includes the 6.120 note utility files and the files changed for 6.122. New modules must be uploaded along with app.py.

Keep the current Streamlit Secrets and encryption key. Reboot the app after uploading the files and confirm Version 6.122. Generate a fresh handoff and note. Paste current source results if the saved handoff does not yet contain the requested toxicology tests.

This is an update package for an existing 6.120 or 6.121 installation. It is not a standalone repository. Dependencies and the stored patient schema are unchanged. This release was tested locally and has not been deployed to the live app.

## Included changes

| Area | Result |
| --- | --- |
| MRSA | An absent screen displays NOT TESTED in bold. Existing results and pending tests retain their status. A failed import or an excluded result is not labeled as an absent test. |
| Overdose and toxidrome | Relevant active diagnoses and poisoning or toxic-effect ICD-10 codes select @ACKZTOXIDROME@. Code-only adverse effects, underdosing and sequelae do not supply an overdose trigger. |
| Brain hemorrhage | Intracranial hemorrhage, including epidural and subdural hemorrhage, selects @ACKZTBI@. Explicit spinal and peripheral hemorrhage does not qualify. This plan mapping does not independently select a traumatic brain injury examination. |
| Child abuse and nonaccidental trauma | Relevant diagnoses and codes select @ACKZNAT@. Suspected abuse stays identified as suspected in the evidence. Ruled-out or negated findings do not select the phrase. NAT and TBI phrases can appear together. |
| Electrolyte diagnoses | Supported electrolyte diagnoses need a matching current laboratory abnormality or active targeted supplementation or infusion. Normal values can remain supported during replacement. Routine maintenance fluids and standard PN do not count as targeted replacement. |
| Heparin flush | Routine flush and lock orders no longer select @ACKZATRISKFORCENTRALVENOUSCATHETEROCCLUSION@, including through older saved medication mappings. The medication still appears in the note. |
| Low serum CO2 | A low result automatically selects @ACKZMETABOLICACIDOSIS@ without requiring an inferred cause or a setup step. |
| BMP | A calculated anion gap appears with the BMP. Date-only pairing and US units assumed annotations are omitted from the BMP display. |
| Toxicology | A relevant diagnosis adds a compact panel with measured serum osmolality, acetaminophen, salicylate, ethanol and the calculated osmolal gap when the needed results can be paired. OSMOLALITY, ASA and ACTMNPHEN show the two latest supplied eligible levels as an older-to-newer arrow trend. |
| Tobramycin nebulizers | Inhaled tobramycin selects @ACKZCHRPSEUDOMONASCOLON@ as requested for prophylaxis. That medication alone no longer supplies a sepsis trigger. IV and eye-drop routes do not select the colonization phrase. |
| CAPD | CAPD appears under Neurobehavioral Monitoring in the handoff and generated note. CAPD alone does not select an extubated examination. A score of zero remains visible. Sedation and withdrawal scores retain their existing section. |

SmartPhrase names are normalized to uppercase. Existing Epic field references and SmartList identifiers retain their original syntax.

## General metabolic acidosis SmartPhrase

The general metabolic acidosis phrase is now set to @ACKZMETABOLICACIDOSIS@ in the built-in catalog. Generate the note normally. No phrase entry or Save phrase settings step is needed. The separate metabolic acidosis setup field has been removed.

Low serum CO2 continues to select the general phrase under the existing low-result rule. The generator does not infer a shock or respiratory-distress cause from that result alone. A documented specific cause keeps its existing specific phrase. SmartPhrase references remain uppercase in text and Word output.

## Overdose laboratory trends

The existing laboratory parser now recognizes these exact Epic result components:

| Epic component | Handoff label |
| --- | --- |
| OSMOLALITY | Serum osmolality |
| ASA | Salicylate |
| ACTMNPHEN | Acetaminophen |

For an overdose or poisoning diagnosis, each of these tests can show its two latest supplied eligible results in the same older-to-newer arrow format used for lactate. A single result appears once. Source values, units and flags remain intact. For same-day trends, the displayed date belongs to the latest result. Trends spanning calendar days retain both dates. Results remain subject to the existing inclusion and future-date checks, with no new 24-hour cutoff.

These names use the established Component, Value, Date parsing approach. A No results found message does not create a measured level. The osmolar-gap calculation continues to use a separate raw osmolality result and compatible chemistry results. The trend text is never used as a calculation input.

## Calculation and result rules

Anion gap = sodium - chloride - serum total CO2. Potassium is excluded. Albumin correction is not applied.

Calculated osmolality = 2 × sodium + glucose/18 + BUN/2.8 + ethanol/4.6, with glucose, BUN and ethanol in mg/dL. Osmolal gap = measured serum osmolality - calculated osmolality. Recognized SI units are converted before calculation. The ethanol divisor is the named ETHANOL_DIVISOR_MG_DL constant in lab_calculations.py.

The calculation requires compatible collection information. Explicit collection times must agree. Date-only pairing is allowed only when each needed analyte has one unambiguous result on that date, and that pairing remains recorded in the result metadata. Common unitless Epic results use the conventional US units. The BMP omits the Date-only pairing and US units assumed display notes. The separate toxicology panel retains its existing annotations.

Missing ethanol produces a clearly labeled gap without an ethanol correction. A numeric detection limit produces a bounded interval when possible. Missing or incompatible required results leave the gap unavailable. Pending and censored results keep their source meaning. Urine osmolality and calculated osmolality are not substituted for measured serum osmolality. The app does not add an abnormal-gap threshold or infer a toxic alcohol diagnosis from the calculation.

The handoff keeps each displayed toxicology result's collection date. When the results share a timestamp, the compact panel uses one shared timestamp. Stored source results are not modified.

Laboratories use different osmolal-gap equations. This release uses the equation stated above. The ethanol divisor of 4.6 is supported by Nguyen and colleagues' experimental study, Is the Osmolal Concentration of Ethanol Greater Than Its Molar Concentration? See https://pubmed.ncbi.nlm.nih.gov/31970159/ . An alternative clinically derived ethanol coefficient is described at https://pubmed.ncbi.nlm.nih.gov/11719745/ .

For the anion-gap definition, see Mayo Clinic Laboratories' electrolyte panel documentation at https://www.mayocliniclabs.com/test-catalog/overview/113632 . Collection pairing is consistent with the same-sample principle described in the University of Iowa laboratory handbook at https://www.healthcare.uiowa.edu/path_handbook/appendix/chem/osmo_gap.html . Iowa's local equation differs from the equation chosen here.

## Diagnosis display and source preservation

The handoff filter removes unsupported standalone electrolyte diagnosis lines from rendered output. It preserves the stored diagnosis source. Mixed narrative lines containing other diagnoses are retained intact so that filtering cannot erase unrelated clinical information. Automatic electrolyte note phrases still require corroboration.

Current supported electrolyte mappings are hyperkalemia, hypokalemia, hypernatremia, hyponatremia, hypocalcemia, hypomagnesemia and hypophosphatemia. The filter uses the same source flags, configured low limits and active medication selection as the existing app.

## Verification

Synthetic integration cases cover text, HTML, PDF and Word output, along with the native Streamlit note utility. The handoff PDF and generated Word pages were rendered and visually inspected. Regression coverage includes collection timing, unit conversion, missing results, detection limits, diagnosis negation, medication routes, saved mappings, CAPD zero and preservation of the original patient data.

See VALIDATION_PENDING_6122.txt for the verification record, UPDATE_FILES.txt for installation details and BUILD_MANIFEST_6122.json for package file hashes.
