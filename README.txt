PICU Handoff v6.158
Room entry update for v6.157

Installation
Unzip the update and upload app.py, models.py and error_store.py together to the root of conkraw/f11. Replace the existing copies in one commit. Leave other app files, settings and encrypted data in place. The tests folder is optional for deployment. Once the app restarts, check that the sidebar displays Version 6.158.

Room behavior
Choose Other room and enter a four-digit number starting with 4. Opening 4401, P4401 or p4401 selects P4401. An accidental PP4401 also becomes P4401. The same rule applies when editing the room list in Admin. No room numbers were added to the preset list.

OR and ER remain as entered. Other numbers, lengths and custom labels such as OR 2 and 4401-A keep the previous behavior.

Existing handoffs
A single matching record keeps its handoff ID, fields and timestamps when its room label is updated. If two existing handoffs share a number, the app keeps both original labels. Select the exact room from the dropdown to review them. Typing an ambiguous number cannot open either record.

Verification
The synthetic tests cover every number from 1000 to 9999, alternate prefixes, saved handoffs, open drafts, encrypted archive loading, conflicting labels, removal and undo, and exported room labels. To rerun the room-specific tests in the repository with development dependencies installed, run the following command.

python -m pytest -q tests/test_room_prefix.py
