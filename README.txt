PICU Handoff v6.157
Nitric oxide setpoint correction for v6.156

Extract this ZIP. Upload app.py, error_store.py and nitric_oxide.py together
to the existing folder containing app.py. Replace all three matching files.
The tests folder and manifest are optional. No configuration change is needed.

After Streamlit shows version 6.157, re-import the complete current SmartPhrase
for the affected room. Preserve any manual edits first. Replace room handoff
clears those edits. An older saved handoff cannot recover the missing number
because the original paste was discarded.

The Supplemental Gases section in C can now report the nitric oxide Set field
as either 5 or 5 ppm. Both display as NO @ 5 ppm. The observed reading,
nitrogen dioxide, FiO2 and medication orders cannot supply the setpoint.
Methemoglobin remains directly below NO with the existing 24-hour rule.

This update does not change how AD handles isolated cerebral rSO2 readings.
