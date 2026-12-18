PICU Handoff v6.160
Update for v6.159 in conkraw/f11

Installation
Extract the ZIP. Upload all 10 Python files in its top level to the root of the existing repository in one commit. Keep the other app files, templates, settings and stored data in place. No new packages are needed. The tests folder and manifest are optional for deployment.

Confirm the sidebar shows Version 6.160 after the app restarts. Generate fresh Word files. Existing downloads retain their original layout.

Handoff
Magnesium sulfate appears under Hypomagnesemia in FEN / GI, including orders with a frequency of Once. Phytonadione appears under Coagulopathy in Hematology. The app honors explicit category and visibility choices. These headings organize medication orders and do not by themselves establish a diagnosis or confirm administration.

Cardiovascular shows included proBNP and NT-proBNP results from oldest to newest, with an arrow between them. Values keep their dates, available times, units and flags. Identical displayed results appear once. If same-day results lack collection times, the app assumes the source lists the newest first. Plain BNP stays separate.

Word downloads
Individual and batch notes use left-aligned tables with no indent and a width of 100 percent. The app scales column boundaries to the space between the margins and accounts for merged cells. It now fits a borrowed two-cell CAPD row into the basic neurologic template and keeps the Plan heading with the first plan item. Source templates and Epic phrases are preserved.

Verification
Run the 48 dedicated tests and the new Coagulopathy case in the existing group tests with development dependencies installed.

python -m pytest -q tests/test_medication_headings_6160.py tests/test_probnp_trends.py tests/test_note_alignment_6160.py "tests/test_expanded_medication_groups.py::test_group_override_roundtrip_and_original_fields_kept[coagulopathy]"

All 49 passed. A wider comparison yielded 4,438 passing checks and the same 37 failures seen in v6.159. No new failures appeared. The layout checks covered all 25 Word templates, including the two base documents, and single and batch generation. Rendered page edges and the widths of exported RTF and HTML tables were checked separately. Pasting into a live Epic editor was not tested.
