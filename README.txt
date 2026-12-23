PICU Handoff v6.168
Heliox in respiratory support

Install over v6.167
Extract the ZIP. Add heliox.py and replace the other six top-level Python
files together in the root of conkraw/f11. Keep the rest of the app in
place. Commit the seven files together. No new packages are required.
The tests folder is optional.

Once the app displays version 6.168, import a fresh Epic SmartPhrase.
Previously saved handoffs do not contain the Heliox field.

What appears
If section C lists Heliox under Supplemental Gases and Heliox Percent is
80/20, the respiratory section and the Face Page each show this line.

Heliox 80/20

The mixture comes from that import. Tank pressure, Heliox flow rates and
witness details are omitted. Existing respiratory device settings and FiO2
stay separate. A missing or conflicting mixture displays Heliox alone
with an import notice. A new respiratory import without active Heliox
clears the line. You can also remove it under Respiratory support.

Verification
Run python -m pytest -q tests/test_heliox_6168.py from the updated
repository with its existing test helpers and pytest installed.
The included tests use synthetic data. No patient records are included.
