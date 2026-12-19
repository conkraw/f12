PICU Handoff v6.162
Troponin T trends in Cardiovascular

Install over v6.161
Extract this ZIP. Upload the five Python files at its top level to the root of
conkraw/f11 together in one commit. Keep all other app files and settings.
The tests folder contains optional regression tests. No new dependencies,
data migrations, or changes to Epic phrases are needed.
After Streamlit reloads, check that the sidebar shows Version 6.162.

How it works
The app reads TNT5 results from the Section G lab rows. Cardiovascular shows
Troponin T after NT-proBNP, with one result or an oldest-to-newest series.
Example with synthetic values

Troponin T: 35 (H) [12/15/26 08:00] → 29 (H) [12/15/26 11:00]

The trend uses all included numeric results through the display time.
The app sorts by date, then by time when all results on that day have times.
For same-day results with missing times, it assumes Epic listed the newest
first and reverses the source order. Check this assumption against your Epic
display. The original rows and their flags and units stay in the lab editor.
Repeated results are retained even when their values are equal.

Scheduled draws do not count as results. TNT5 does not appear again in
Lab Results / Trends. A single measurement appears without an arrow.
The PDF packet test now checks the face page and both room pages, with
Troponin T shown only for the room that has a result.

To run the new tests in a development checkout with test dependencies
python -m pytest -q tests/test_tnt5_trends_6162.py tests/test_lab_routing_placement.py
