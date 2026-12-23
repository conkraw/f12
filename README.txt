PICU Handoff v6.169
PEEP on the PICU Face Page

Install over v6.168
Copy the four top-level Python files into the root of conkraw/f11 in one
commit. Keep all other app files, including heliox.py, in place. The tests
folder is optional. No new packages are required.

After the app reloads, open or refresh the Face Page. The PEEP column
appears between Resp support and FiO2 in the preview, Face Page PDF and
combined print packet. It reads the current saved set PEEP in cm H2O
for PRVC, VC and PC. Existing handoffs with this setting work immediately.

A dash means the value is missing or the mode does not use this column.
A question mark means the support or value is unclear. The column never
uses a prior mode, CPAP trial, or noninvasive EPAP as a substitute.
Existing CPAP and NAVA labels and Heliox display stay in place.

Verification
All 38 new tests passed. Among the 746 previously selected tests, both
v6.168 and v6.169 passed 744. The same two checks failed on both versions.
One expects a two-room print packet to omit its Face Page. The other
expects a CAPD label when no CAPD score was supplied. This update leaves
those behaviors unchanged.
