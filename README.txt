PICU Handoff v6.165
Coagulopathy trigger: INR greater than 1.5

Install over v6.164
Extract this ZIP. Upload all four top-level Python files together to the root
of conkraw/f11 in one commit. The tests folder is optional.
This update adds no runtime dependencies. After the app reloads, check for
Version 6.165 and generate a fresh handoff or note.

Behavior
The automatic Coagulopathy problem and lab-based note suggestion require the
latest eligible measured INR to be strictly greater than 1.5. An INR of 1.5
or lower does not trigger the problem, even if the source marks it high.
Values above 1.5 can trigger the problem without a high flag.
Missing or unusable INR results do not trigger the problem.
High PT or PTT and low fibrinogen alone do not trigger it.

The app uses its existing laboratory inclusion and date-selection rules.
Source diagnoses and explicit manual note selections remain available.
Phytonadione keeps its Hematology medication heading.

Validation
544 targeted tests passed across the INR threshold, laboratory problem review,
source findings, handoff output, generated notes and medication display tests.
The regression tests use synthetic data.
