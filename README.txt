PICU Handoff v6.167

Copy the nine runtime Python files to the existing repository. For diet-only TPN orders, also run python apply_diet_monitoring.py in the repository root, then commit the modified nutrition_display.py. The installer is not a runtime module.

Propofol: CK, TRIG and lactate trends, oldest to newest, latest date only, across available included measured nonfuture labs. TPN: latest TRIG only. Digoxin retains v6.166 behavior. Prior INR and fibrinogen updates included. Existing laboratory display remains unchanged.

Validation: Python compilation and isolated monitoring selection test. Full application integration and actual Epic paste parsing not tested because the update archive lacks the remaining repository dependencies.

PICU Handoff v6.166
Hypofibrinogenemia and dated digoxin levels

Install over v6.164 or v6.165
This package includes the preceding INR cutoff update.
Extract this ZIP and upload all eight top-level Python files together to the
root of conkraw/f11 in one commit. The tests folder is optional.
No runtime dependencies are added. After the app reloads, check for
Version 6.166 and generate a fresh handoff or note.

Hypofibrinogenemia
The latest eligible FIB or FIBRINOGEN result below 200 mg/dL adds the separate
Hypofibrinogenemia entry to Problems. Exactly 200 does not trigger it.
A source low flag is not required. Missing units use the configured mg/dL
scale. Explicit other units and unusable results do not trigger it.
The existing review and dismissal controls apply to this new problem.
No new Epic plan phrase is introduced.

Digoxin
When a visible, included active digoxin order is present, the most recent
included measured digoxin level appears once directly beneath the medication.
The source value, units, flags and date are retained, for example:
  Digoxin level: 0.8 ng/mL [12/20/2026 0900]
There is no 24-hour or admission cutoff for this dated last-checked value.
A newer pending or unusable specimen does not replace the last actual result.
Future results are excluded. Held, discontinued, future, hidden and excluded
orders do not receive the level. Digoxin immune Fab is not treated as digoxin.
The level follows the medication's saved category in text, HTML and PDF.
It is removed from the lower laboratory display only while shown under the
active medication. The original imported laboratory rows remain unchanged.

INR update included
Automatic coagulopathy requires INR strictly greater than 1.5, including for
lab-based note suggestions. An INR of exactly 1.5 does not trigger it.
PT/PTT and fibrinogen abnormalities alone do not trigger Coagulopathy.
Documented diagnoses and explicit manual note selections remain available.

Validation
636 focused and related tests passed, including 107 new tests for fibrinogen
and digoxin. Handoff text, HTML and PDF, dated result selection, medication
placement, patient separation and the previous INR rule were checked.
A wider check also reproduced 22 existing failures on the unchanged v6.164
baseline: 21 old custom-category fixtures collide with the current built-in
Bronchodilators category, and one legacy v5 archive migration fixture fails.
These failures also occur before this update and were not changed here.
All test data are synthetic. All eight runtime files passed syntax parsing.
