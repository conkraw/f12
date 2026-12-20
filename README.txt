PICU Handoff v6.163

Installation over v6.162
Save any in-progress note edits before updating. Extract the ZIP and upload
the seven top-level Python files together to the root of conkraw/f11 in
one commit. Leave the remaining files and Streamlit settings in place.
The tests folder is optional. After Streamlit reloads, check for Version
6.163. Generate a fresh note or PDF to see the new placement.

Automatic handoff placement
Remdesivir and standalone vitamin A go under Infectious Disease > Antivirals.
Levalbuterol goes under Respiratory > Bronchodilators.
Cetirizine and the spelling cetirzine go under Respiratory > Antihistamine.
Spironolactone goes under Cardiovascular > Diuretics.

The vitamin A placement is a display preference. It excludes multivitamins,
A&D combinations and topical vitamin A products. Remdesivir and vitamin A
do not by themselves trigger the sepsis review prompt. Existing FEN/GI
diuretics stay in place. When the only diuretic is under Cardiovascular,
the generic empty Diuretics heading in FEN/GI is suppressed.

Source orders, doses, hidden orders, override pulls and explicit category
choices are preserved. If a saved manual rule places a medication elsewhere,
its category takes priority over the new automatic placement.

No new runtime dependencies or changes to the encrypted archive are needed.
The regression tests use synthetic data. In a development checkout run
python -m pytest -q tests/test_medication_routing_6163.py
