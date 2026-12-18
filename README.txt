PICU Handoff v6.161
Word table width update for v6.160

Installation
Extract the ZIP. Upload app.py, error_store.py, note_utility.py and note_word.py together to the root of conkraw/f11. Leave the existing templates, settings and all other app files in place. The tests folder and manifest are optional for deployment. No new dependencies are required.

After the sidebar shows Version 6.161, generate a fresh note or batch. The update applies to new Word downloads. Your Epic phrases need no changes.

What changed
The expanded Epic phrases in the reference document all used a 13,405-twip table grid. The previous note tables were 450 twips narrower after the paste. Generated progress notes and attending attestations now use the same physical widths and left edge as those phrases. Merged rows keep their full width. The ventilator pressure control and arterial line sections also use the same row alignment as the rest of the note. Text alignment, shading, SmartLinks, source templates and page margins stay intact.

Checks
The sample and generated Word files were checked in a document renderer, HTML and RTF. Direct paste into the live Epic editor still needs confirmation. Other Epic phrases with different built-in widths may display differently.

To repeat the focused checks in the updated repository, install the development requirements and run the following command.

python -m pytest -q tests/test_note_alignment_6160.py tests/test_note_word.py tests/test_note_word_neuro.py tests/test_note_word_fengi.py tests/test_note_word_cardiorespiratory.py tests/test_neurobehavioral_monitoring.py tests/test_note_batch.py
