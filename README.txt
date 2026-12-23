PICU Handoff v6.170
HMPV on the handoff and Face Page

Install over v6.169
Copy the four top-level Python files into the root of conkraw/f11 in one
commit. Keep the remaining app files in place. The tests folder is optional.
No new packages are required.

Refresh the Face Page after the app reloads. Section O now displays a
positive HUMMETARNA result as HMPV in the handoff and Face Page RVP column.
The original component, result and date remain available in Labs / Vitals.
The update also recognizes older saved default labels and keeps custom
labels. A newer negative or pending result supersedes an older positive.
Conflicting latest results across aliases prompt review on import.

This update does not add a diagnosis or Epic plan phrase. The existing
Heliox and PEEP displays stay in place.

Verification
All 25 new tests passed. The wider comparison found 915 passing tests and
the same four failures before and after the update. Two earlier tests count
print pages without the Face Page. The other two concern an absent CAPD
label and an older schema 9 migration example. The package includes only
source files, synthetic tests and update documentation.
