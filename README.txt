PICU Handoff v6.172
Lab Schedule review marks

Install over v6.171

Upload all six top-level Python files together to the existing app folder.
Include the new lab_review.py file. Leave the other app files in place.
No new dependencies or changes to saved handoffs are required. The tests
folder is optional.

Open Lab Schedule or preview the handoff after the app reloads. An
asterisk before an order means review for possible de-escalation. All
orders and their durations stay visible. Nothing is canceled or changed
in Epic. The app uses the imported handoff snapshot, not a live chart.

Review rules

CBC with or without differential
Mark a recurring CBC when no active IV heparin infusion is documented.
Held, paused, stopped, and future infusions, boluses, locks and flushes
do not count as running. The local 1 unit/mL heparin in 0.45% NaCl
formulation ordered only in mL/hr is treated as line fluid. An active
heparin drip with a units/hr or units/kg/hr rate still counts.
A failed medication import or unclear infusion status suppresses the
mark. An empty medication list counts as no documented infusion. Check
the medication import if that section was omitted from the paste.

BMP
Mark every 12 hours. BID alone does not specify a 12-hour interval.

Coagulation
Mark PT, INR, PT/INR and combined coagulation panels ordered at least
daily when the latest usable INR is strictly below 1.3. An INR of 1.3
does not qualify. Standalone PTT, aPTT, fibrinogen, D-dimer and anti-Xa
orders are outside this rule.

CMP and liver panels
Use the liver results for both. Require numeric AST, ALT, alkaline
phosphatase, total bilirubin and albumin with no abnormal flags at the
latest reported date and time. Direct bilirubin, total protein and GGT
are also checked when present with that set. The BMP components of a CMP
are not evaluated by this rule. The app uses the absence of Epic flags
as a proxy. It does not apply separate pediatric reference ranges.

Only recurring orders in the current Active IP Orders report are marked.
One-time, STAT and as-needed orders stay unmarked. Lab-dependent marks
are withheld for missing, hidden, conflicting or unreadable latest
results or a failed laboratory import. Older results do not fill gaps.
Date-only results cannot establish that tests came from the same draw.
There is no extra age cutoff on the latest result for this admission.
Confirm current results and medications in Epic before changing orders.

Testing
184 new checks passed. The same four older failures occurred before and
after the update, involving print page counts, CAPD and legacy migration.
