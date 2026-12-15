PICU Handoff v6.156
Update for v6.155

Installation

Extract this ZIP. Upload all 20 Python files at the top level together to the
existing conkraw/f11 folder that contains app.py. Include the new file
nitric_oxide.py. Replace the matching files and leave the rest of your app in
place. The tests folder and documentation are optional.

After Streamlit reloads, look for Version 6.156 in the sidebar. Use the next
complete SmartPhrase import to populate the new fields. The app does not retain
the original paste, so it cannot recover these fields from an older import.
Replacing a handoff still clears that room's manual notes. Preserve any edits
you need before replacing a room.

No new package, password, template or configuration change is required.

Reading the handoff

Neurologic
The EVD status comes from V. The ordered setting comes from the final field
of a matching active Drain/Tube Care order in AH, under Nursing. For example,
an open drain ordered at 10 displays "EVD: Open | Ordered setting: 10".
A unit appears only when the source includes it. The app ignores ICP limits
and volumes in comments. It withholds ambiguous settings and avoids attaching
them to a clamped or removed drain. With no V section, an unambiguous order
can appear as "EVD order: 10" without asserting an open drain.

Vecuronium infusions appear under Paralytic Infusions. PRN vecuronium
injections remain under Paralytic PRN.

Respiratory
When C names Nitric Oxide under Supplemental Gases, the app reads Parts per
Million Nitric Oxide Set. Only that field supplies the number in "NO @ 5 ppm".
Measured NO, NO2 and FiO2 are excluded. A missing or conflicting setpoint
displays "NO setpoint unavailable". A zero setting suppresses the therapy.

The latest eligible METHB result from G prints directly below NO with its
source date. The existing 24-hour window applies. A date without a time
qualifies only if the start of that Eastern date falls within the window.
An unavailable result is labeled. Without NO, recent METHB remains in
Cardiovascular. The Respiratory support editor can remove NO from a handoff.

Hematology
The Q block supplies Absolute Reticulocyte Count (RETICNUM). One value prints
alone. With two or more usable values, the two most recent print from older
to newer with an arrow and the latest date. For results on the same date with
no time, the first listed result is treated as the latest. Flags stay with
the results. Percentage values are excluded.

Medication groups
Cardiovascular groups alprostadil under Prostaglandin Therapy.
Infectious Disease groups peramivir with oseltamivir (Tamiflu) under Antivirals
or a single mapped Tamiflu subcategory in that system.
FEN / GI groups cholecalciferol under Vitamin D Supplementation and standalone
potassium replacement under Hypokalemia. Potassium in maintenance fluids or
parenteral nutrition does not enter that group.

Specific medication overrides and hidden orders are respected. A generic
vecuronium rule that would mix PRN injections with infusions gives way to
the formulation and frequency. The two influenza antivirals alone do not
trigger the sepsis prompt. Hypokalemia is a display heading. The app keeps
its existing lab and medication rules for note review.

Verify imported values against Epic before using the handoff.
