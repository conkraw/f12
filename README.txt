PICU Handoff v6.154
Quick face page in Utilities

Install over your current v6.153 app

1. Extract this ZIP.
2. Upload these four Python files into the same GitHub folder as your current app.py:
   app.py
   admin_access.py
   error_store.py
   face_page_utility.py
3. Replace the three existing files and add face_page_utility.py.
4. Wait for Streamlit to reload the app. The displayed version should be 6.154.
5. Open Utilities and select Show PICU Face Page.

The tests folder and validation documents are included for review. They are not
required to run the app. No new package or configuration setting is needed.

Using the face page

The control is at the top of Utilities, above the note generator. It uses your
existing Utilities access. Show PICU Face Page opens the condensed patient table
in the app. Refresh PICU Face Page rebuilds it from the current handoffs. Hide
face page closes the preview. Download face page (PDF) downloads that table only.

The preview includes saved handoffs and current session edits. It uses the same
patient inclusion rules and room ordering as the existing print workflow. Its
prepared timestamp also controls the matching PDF. Refresh after making changes.
If a newer saved handoff conflicts with an open draft, load that room's saved
handoff before opening the preview.

Showing the preview does not save handoffs. Preview and download do not generate
patient handoff bodies, consume an education one-pager's 14-day rotation, or add
a CAPD print audit. Existing printed face-page columns and clinical data rules
are unchanged. Long tables retain every patient and can continue onto another
PDF page when necessary.

This ZIP is an upload-ready update, not a deployed change. It is based on the
current conkraw/f11 main commit f41cddfe873a8820ff2394121db276c9a5397cde.
