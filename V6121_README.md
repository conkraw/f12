# PICU Handoff 6.121

This release implements the pending handoff and note-generator changes collected through November 30, 2026. It updates the recovered 6.120 source.

## Apply the update

Extract PICU_Handoff_v6_121_Update.zip and copy every included file into the existing 6.120 app repository, preserving the folder structure. The ZIP includes the 6.120 note utility files and the files changed for 6.121. New modules must be uploaded along with app.py.

Keep the current Streamlit Secrets and encryption key. Reboot the app after uploading the files and confirm Version 6.121. Generate a fresh handoff and note. Paste current source results if the saved handoff does not yet contain the requested toxicology tests.

This is an update package for an existing 6.120 installation. It is not a standalone repository. Dependencies and the stored patient schema are unchanged. This release was tested locally and has not been deployed to the live app.

## Included changes

| Area | Result |
| --- | --- |
| MRSA | An absent screen displays NOT TESTED in bold. Existing results and pending tests retain their status. A failed import or an excluded result is not labeled as an absent test. |
| Overdose and toxidrome | Relevant active diagnoses and poisoning or toxic-effect ICD-10 codes select @ACKZTOXIDROME@. Code-only adverse effects, underdosing and sequelae do not supply an overdose trigger. |
| Brain hemorrhage | Intracranial hemorrhage, including epidural and subdural hemorrhage, selects @ACKZTBI@. Explicit spinal and peripheral hemorrhage does not qualify. This plan mapping does not independently select a traumatic brain injury examination. |
| Child abuse and nonaccidental trauma | Relevant diagnoses and codes select @ACKZNAT@. Suspected abuse stays identified as suspected in the evidence. Ruled-out or negated findings do not select the phrase. NAT and TBI phrases can appear together. |
| Electrolyte diagnoses | Supported electrolyte diagnoses need a matching current laboratory abnormality or active targeted supplementation or infusion. Normal values can remain supported during replacement. Routine maintenance fluids and standard PN do not count as targeted replacement. |
| Heparin flush | Routine flush and lock orders no longer select @ACKZATRISKFORCENTRALVENOUSCATHETEROCCLUSION@, including through older saved medication mappings. The medication still appears in the note. |
| Low serum CO2 | A low result selects the generic metabolic acidosis entry without requiring an inferred cause. The exact SmartPhrase name can be configured as described below. |
| BMP | A calculated anion gap appears with the BMP. |
| Toxicology | A relevant diagnosis adds a compact panel with measured serum osmolality, acetaminophen, salicylate, ethanol and the calculated osmolal gap when the needed results can be paired. |
| Tobramycin nebulizers | Inhaled tobramycin selects @ACKZCHRPSEUDOMONASCOLON@ as requested for prophylaxis. That medication alone no longer supplies a sepsis trigger. IV and eye-drop routes do not select the colonization phrase. |
| CAPD | CAPD appears under Neurobehavioral Monitoring in the handoff and generated note. CAPD alone does not select an extubated examination. A score of zero remains visible. Sedation and withdrawal scores retain their existing section. |

SmartPhrase names are normalized to uppercase. Existing Epic field references and SmartList identifiers retain their original syntax.

## General metabolic acidosis SmartPhrase

The exact name of the user's general metabolic acidosis phrase was not supplied in the pending requests. This release does not invent an Epic identifier.

Open Utilities, then Epic phrase settings. Enter the exact name in General metabolic acidosis SmartPhrase and choose Save phrase settings. The setting accepts the name with or without its surrounding @ characters and saves it in uppercase.

Until configured, the generated text and Word document include an editable METABOLIC ACIDOSIS plan line. The former message requiring a documented cause before selecting an acidosis entry is removed. The generator does not infer a shock or respiratory-distress cause from low CO2 alone.

## Calculation and result rules

Anion gap = sodium - chloride - serum total CO2. Potassium is excluded. Albumin correction is not applied.

Calculated osmolality = 2 × sodium + glucose/18 + BUN/2.8 + ethanol/4.6, with glucose, BUN and ethanol in mg/dL. Osmolal gap = measured serum osmolality - calculated osmolality. Recognized SI units are converted before calculation. The ethanol divisor is the named ETHANOL_DIVISOR_MG_DL constant in lab_calculations.py.

The calculation requires compatible collection information. Explicit collection times must agree. Date-only pairing is allowed only when each needed analyte has one unambiguous result on that date, and the output identifies that pairing. Common unitless Epic results use the conventional US units with a visible US units assumed note.

Missing ethanol produces a clearly labeled gap without an ethanol correction. A numeric detection limit produces a bounded interval when possible. Missing or incompatible required results leave the gap unavailable. Pending and censored results keep their source meaning. Urine osmolality and calculated osmolality are not substituted for measured serum osmolality. The app does not add an abnormal-gap threshold or infer a toxic alcohol diagnosis from the calculation.

The handoff keeps each displayed toxicology result's collection date. When the results share a timestamp, the compact panel uses one shared timestamp. Stored source results are not modified.

Laboratories use different osmolal-gap equations. This release uses the equation stated above. The ethanol divisor of 4.6 is supported by Nguyen and colleagues' experimental study, Is the Osmolal Concentration of Ethanol Greater Than Its Molar Concentration? See https://pubmed.ncbi.nlm.nih.gov/31970159/ . An alternative clinically derived ethanol coefficient is described at https://pubmed.ncbi.nlm.nih.gov/11719745/ .

For the anion-gap definition, see Mayo Clinic Laboratories' electrolyte panel documentation at https://www.mayocliniclabs.com/test-catalog/overview/113632 . Collection pairing is consistent with the same-sample principle described in the University of Iowa laboratory handbook at https://www.healthcare.uiowa.edu/path_handbook/appendix/chem/osmo_gap.html . Iowa's local equation differs from the equation chosen here.

## Diagnosis display and source preservation

The handoff filter removes unsupported standalone electrolyte diagnosis lines from rendered output. It preserves the stored diagnosis source. Mixed narrative lines containing other diagnoses are retained intact so that filtering cannot erase unrelated clinical information. Automatic electrolyte note phrases still require corroboration.

Current supported electrolyte mappings are hyperkalemia, hypokalemia, hypernatremia, hyponatremia, hypocalcemia, hypomagnesemia and hypophosphatemia. The filter uses the same source flags, configured low limits and active medication selection as the existing app.

## Verification

Synthetic integration cases cover text, HTML, PDF and Word output, along with the native Streamlit note utility. The handoff PDF and generated Word pages were rendered and visually inspected. Regression coverage includes collection timing, unit conversion, missing results, detection limits, diagnosis negation, medication routes, saved mappings, CAPD zero and preservation of the original patient data.

See VALIDATION_PENDING_6121.txt for the verification record, UPDATE_FILES.txt for installation details and BUILD_MANIFEST_6121.json for package file hashes.
