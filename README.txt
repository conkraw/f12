PICU Handoff v6.155
Landscape Word note downloads

Install over v6.154

Extract this ZIP. Upload all four Python files into the same GitHub folder as
your existing app.py, replacing the current copies:

app.py
error_store.py
note_utility.py
note_word.py

Wait for Streamlit to reload. The app should display version 6.155. Generate
fresh notes or a new all-notes ZIP after the update.

What changes

Every section in generated Word progress notes and attending attestations is
explicitly set to landscape. This applies to individual Word downloads and all
Word documents inside the all-notes ZIP.

Existing paper dimensions are rotated when needed. Your current templates use
11 by 8.5 inch landscape pages. Margins, tables, SmartPhrases, note wording and
diagnosis review behavior are preserved. The original template files stay intact.
Previously prepared single notes and ZIPs require regeneration under the new
format version. Files already downloaded are not rewritten by an app update.

No template upload, new dependency, password or configuration change is needed.
The validation and manifest files are included for reference and do not need to
be uploaded to run the app.

This is an upload-ready update, not a deployed change. It is based on conkraw/f11
main at a140bd348db0c9b3df13d4687f3b6e1d62ee1732, verified as v6.154.
