PICU Handoff v6.164
12-point Aptos for progress notes and attending attestations

Install over v6.163
Save any in-progress work first. Extract this ZIP. Upload the four top-level
Python files together to the root of conkraw/f11 in one commit. Keep your
existing templates, other application files and Streamlit settings.
The tests folder is optional. This update adds no runtime dependencies.

After the app reloads, check for Version 6.164. Generate a fresh Word file
or ZIP from Utilities. Previously downloaded files remain unchanged.

How it works
The app applies 12-point Aptos to Word text, headings, table cells, SmartLink
placeholders, medication lists, plan phrases and the default paragraph style.
It preserves emphasis, section order and the existing Epic table dimensions.
The preview requests Aptos at 12 pt. The preview and Word may substitute a
font if Aptos is unavailable on the viewing computer. Use the Word download
for formatted text. Plain text files cannot carry fonts.

Epic controls the content and formatting inserted when a phrase expands.
The app does not edit Epic phrases or change handoff PDF fonts.
