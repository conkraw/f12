# PICU Handoff 6.123

## Dated SBS display

The handoff reads the dated SBS table in section K of the Epic paste. It pairs the value with its source date and time and displays the latest eligible entry.

| Source entry | Handoff display |
| --- | --- |
| Dated SBS up to and including 48 hours old | Score and source date and time |
| Dated SBS older than 48 hours with a current invasive ventilator mode | Score and source date and time |
| Dated SBS older than 48 hours without a qualifying current invasive mode | SBS: None |
| Empty SBS field or value without a source recording date | SBS: None |

For example, a target recorded as SBS -1 at 11/29/26 0904 displays as:

`SBS target: -1 [11/29/2026 09:04]`

The label remains SBS target when Epic supplies Target Arousal Level (SBS). An observed SBS retains the SBS label. Zero is a valid value.

The 48-hour interval is calculated from the actual recorded timestamp when the handoff is generated. Pasting the same entry again does not make it newer. Import time and the older SBS Last 24 Hours snapshot time are not used as recording timestamps. Future or conflicting entries do not supply a displayed score.

PRVC, PC, invasive NAVA, invasive AVAPS, and the existing supported invasive modes qualify for the older-value exception. BiPAP, BiLevel NIV, CPAP NIV, NAVA NIV, AVAPS NIV, HFNC, and an empty or unknown mode do not. The current selected mode comes from the existing latest-mode logic. An explicitly uncertain mode history does not authorize an older SBS.

If Epic supplies only a date, the handoff prints only that date. Without a recording time, the cutoff uses the earliest possible time on that date. It does not display an invented time.

CAPD remains in Neurobehavioral Monitoring. WAT remains in Sedation Monitoring. Existing inclusion controls and failed-import handling remain effective. An untouched room remains empty for print-all selection. A successfully imported empty K section displays SBS: None.

## Install

Copy every file in PICU_Handoff_v6_123_Update.zip into the existing application repository and preserve the templates and tests folder structure. This cumulative package supports an existing 6.120, 6.121, or 6.122 installation and includes the preceding 6.122 update.

Keep the existing Streamlit Secrets and encryption key. Restart the application and confirm Version 6.123. Paste the current full Epic handoff so the new dated K table is imported, then generate a fresh handoff.

The application files changed for this SBS release are app.py, error_store.py, importing.py, and sbs.py. The archive schema and runtime dependencies are unchanged.

This package was tested locally. The live Streamlit application is updated when these files are installed.

## Previous release

V6122_README.md contains the prior release details. VALIDATION_SBS_6123.txt records the focused verification for this release, and BUILD_MANIFEST_6123.json records the package file hashes.
