# PICU Handoff v6.153

This update removes the Education overdose checkbox and adds an ICP / CPP monitoring trigger.

## Upload

Extract the ZIP and replace all five top-level Python files in the app folder containing `app.py`, then restart the app:

```text
app.py
education_rules.py
education_store.py
education_ui.py
error_store.py
```

This package updates the installed v6.152 app. Its source was checked against `conkraw/f11` commit `73f5a6948406beebe901721452d978303adc6bc7`. All available application files and templates matched that revision before editing. Keep the remaining v6.152 files, requirements and templates. No new dependencies or credentials are needed.

## Manual diagnosis triggers

The Overdose or poisoning diagnosis checkbox is removed. Use Diagnosis terms, one per line for overdose, poisoning or any other diagnosis terms you want to associate with a teaching sheet.

Existing saved sheets are not silently changed. If a sheet used the old overdose shortcut, its editor shows a short explanation. Enter the diagnosis terms you want and save the sheet to replace that shortcut with the visible triggers. Its existing PDF, identity and 14-day use history are preserved.

## ICP / CPP monitoring

In Education, open the teaching sheet and choose ICP / CPP monitoring under Monitoring triggers. Save the sheet. You can use this option on its own or combine it with diagnosis, medication and respiratory-mode triggers.

The monitoring option matches a patient with an included, readable ICP or CPP measurement or range in the existing M / ICP Trends data. It also recognizes a current included ICP monitor or EVD in the U or V device inventory. Either ICP or CPP is sufficient. Zero is a valid reading. The trigger does not require an elevated value and does not calculate a pressure.

Excluded or unreadable observations, failed imports, future-dated devices, removed or planned devices, and explicit stopped-monitoring documentation do not establish a match. A separate valid source can still establish monitoring when another source is unavailable. Diagnosis text alone does not establish this monitoring trigger.

TBI patients with documented monitoring can activate the teaching sheet. Recognition is independent of which neurologic Word template is selected.

The app uses the current saved handoff snapshot. M pressure rows do not contain observation timestamps, so this feature does not invent a time window or an observation date.

## Printing behavior

The existing Education behavior continues. One eligible patient can activate a teaching sheet. When Match every trigger in one patient is selected, the diagnosis, medication, respiratory mode and monitoring evidence must all belong to the same patient.

Education printing still uses the on-service switch, includes at most one teaching page after the PICU Face Page, and keeps a shared 14-day interval for each sheet. The existing Hospital Service field still supplies the pediatric cardiothoracic surgery exclusion.

PDFs, triggers and use history continue to use the existing encrypted GitHub storage. This update does not change note generation, the ZIP note download, patient handoff formatting or the PICU Face Page layout.

## Verification

118 focused unittest methods passed. The checks cover actual M/V imports, ICP and CPP readings, zero values, ranges, device status and dates, TBI, same-patient rule matching, CTS exclusions, the rendered Education controls, monitoring-only saves, encrypted storage roundtrips, preserved use history, PDF packet composition and protected download callbacks.

All 175 available Python files compile. Only the five application files listed above changed. The test package adds monitoring regression coverage and updates the Education UI tests.

Tests use synthetic handoffs, actual application parsers and PDF/Word engines, actual Fernet encryption, and test-only UI and GitHub adapters. They do not constitute live browser testing or a live deployment. The update has not been pushed to GitHub or deployed by this task.

Prepared December 11, 2026.
