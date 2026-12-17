PICU Handoff v6.159
Face page update for v6.158

Installation
Extract the ZIP. Upload app.py, error_store.py, safety_cover.py and safety_cover_render.py together to the root of conkraw/f11 in one commit. Leave all other app files, settings and encrypted data in place. Confirm the sidebar shows Version 6.159 after the app restarts. The tests folder is optional for deployment.

Face page
Med Dosing Weight follows Age and uses the recorded medication dosing weight, including its unit. A dash means the value is missing or could not be read. Measured weight is never substituted.

PPI and Labs appear just before Daily CXR. PPI checks active, visible medication orders by drug name, including GI prophylaxis and recognized brands that have no assigned group. Famotidine by itself does not count. Labs checks current lab orders from the Active IP Orders section used for Lab Schedule. It includes one-time and recurring lab orders. Imaging, past results and free-text references do not count.

No means the handoff contains no matching active order that the app could verify. Missing or failed imports can also show No. Check the original orders if an import is incomplete. Neither column confirms administration or specimen collection.

The Utilities preview, standalone PDF and print packets share the same 15-column layout. The table starts at 8.5 pt and adjusts to the selected census. Very long lists continue on additional pages with repeated headings.

Verification
After installing the development requirements, run the following command in the repository.

python -m pytest -q tests/test_face_page_6159.py tests/test_safety_cover.py tests/test_safety_cover_print.py tests/test_dosing_weight_display.py
