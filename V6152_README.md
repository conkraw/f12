# PICU Handoff v6.152

This update adds a ZIP download for all generated Word notes and a protected Education workspace for encrypted, reusable one-page teaching PDFs. Education uses the existing `Hospital Service:` field for its cardiothoracic surgery exclusion.

## Install the update

Extract the ZIP. Upload all 12 top-level Python files into the existing app folder that contains `app.py`. Replace the six existing files and add the six new modules listed in `UPDATE_FILES.txt`, then restart the app.

This is an update for version 6.151, based on `conkraw/f11` commit `bc9bb6a7c13343ddf00ed193f8be4e32856c5c42`. The existing requirements, Word templates and other app files remain part of the installation. No additional dependencies, credentials or patient-data migration are needed. The app continues to use its existing private GitHub storage connection and encryption key.

## Generate all notes

Open Utilities with your existing protected-section username and password. Choose Progress note or Attending attestation, then select Generate all notes. Download all notes (.zip) gives you one Word document per current patient handoff, sorted by room.

Each document uses the same note engine, SmartPhrase settings and Word renderer as individual generation. The ZIP uses the automatic suggested plans for each patient. It does not replace your separate, manually reviewed individual-note draft. The existing individual diagnosis review, manual plan selection and note formatting remain available.

Clinical warning banners have been removed from generated-note review. Errors that prevent generation, saving or a valid download remain visible. Review the downloaded documents before using them, as you requested.

The ZIP is created in session memory. It is not saved in the shared patient archive or education storage. A failed build does not publish a partial ZIP. Changes to the current handoffs, patient list or note settings invalidate the prepared batch. Locking the protected sections, leaving them or signing out revokes captured note downloads. The batch limit is 100 notes and 32 MB.

## Set up Education

Open Education in the sidebar and unlock it with the same username and password used for Admin and Utilities. The shared protected session also controls uploads, edits, service settings and reference downloads.

For each one-pager, enter its title, upload a single-page PDF, and add the triggers you want. PDFs must be readable, unencrypted files no larger than 5 MiB. The app encrypts them before saving them to GitHub. Their original page dimensions and vector content are preserved, including portrait pages.

Available triggers are diagnosis terms, medication names and respiratory modes. Enter one term per line. A built-in Overdose or poisoning diagnosis option covers the app's existing toxicology diagnosis recognition. For example, you can associate that option with a toxicology sheet, dobutamine with a vasoactive sheet, or PRVC with the sheet you choose.

Diagnosis and medication terms support case-insensitive exact matching or literal text matching. They are not regular expressions. Mode triggers use the app's recognized current modes. Separate aliases can be entered as separate triggers.

Choose Match any trigger when one matching fact is enough. Choose Match every trigger in one patient when all conditions must belong to the same patient. The matcher never combines a diagnosis from one patient with a medication or mode from another. It reads current included medication information and current confirmed support, with the existing source-failure, stopped-medication and historical-mode protections.

Enable Include education while I am on service when you want the teaching page included. This shared setting starts off and persists across sessions. Individual pages can also be disabled without losing their history. Reload Education refreshes the saved configuration and use dates.

## Use the existing Hospital Service field

Keep the existing `Hospital Service:` line in the A / Diagnoses section of your handoff. No additional service line is needed. For example:

```text
Hospital Service: PICU
```

or:

```text
Hospital Service: Pediatric Cardiothoracic Surgery
```

The app already imports this field and stores it with the patient. Education reads that same saved value. The service appears in the demographics area of the app and the printed patient handoff. It does not add a column to the PICU Face Page.

Education excludes these service labels by default, ignoring capitalization and extra whitespace:

```text
Ped Cardiothoracic Surgery
Peds Cardiothoracic Surgery
Pediatric Cardiothoracic Surgery
```

The Cardiothoracic surgery service labels editor lets you enter the exact wording used in your handoff. Missing service documentation does not establish this exclusion. Cardiac diagnoses, other cardiac services, patient ownership and physician assignment do not exclude a patient.

## Printing and the 14-day interval

Print saved handoffs (PDF) evaluates the selected patients at download time. When Education is on and a page qualifies, the packet contains the PICU Face Page, one education page, then the patient handoffs. It never inserts one teaching page for every patient. An individual patient PDF remains separate from this packet workflow.

If several pages qualify, a never-used page is chosen first. Otherwise the eligible page used longest ago is selected. If no page is due, the packet contains the usual face page and handoffs.

Each education page has its own shared 14-day interval. Its recorded use applies across patients and sessions. Editing its triggers, changing its title, replacing its PDF or toggling its enabled state preserves the interval. Adding the identical PDF as another topic is rejected. Preparing a PDF, checking page counts and opening the protected reference download do not start the interval.

The interval is recorded during the actual guarded packet download. The app cannot observe whether a downloaded file was physically printed. The same captured download can be retried without extending its recorded use time. Concurrent downloads reserve a page through a short lease so separate workers cannot claim it for different packets during the same interval.

Patient versions, census and session access are checked before release. An additional clinical check runs after the education receipt write, so a patient change during that write blocks an older PDF. If a confirmed receipt is followed by a final verification failure, its interval is kept conservatively. If education storage cannot be verified, the app omits the teaching page and preserves the guarded clinical handoff download. A later Print all view reports that education was unavailable.

## Encryption and storage

The education PDFs, titles, triggers, on-service setting, exclusion labels and use history are encrypted with the existing vault key before transmission to the configured private GitHub repository. Assets use opaque identifiers. The encrypted index is separate from the clinical vault.

Education history contains topic identifiers, packet identifiers, revisions and timestamps. It contains no patient names, room identifiers, diagnoses or copied matching evidence. Uploaded filenames are not used as repository paths. No actual teaching PDFs or patient information are included in this update package.

Configuration saves use the current GitHub file version. Stale editors cannot overwrite newer use history or another session's changes. Large encrypted PDF assets are read through GitHub's blob API, which avoids the Contents API's inline-content limit above 1 MB.

Implementation references:

- [GitHub repository contents API](https://docs.github.com/en/rest/repos/contents)
- [GitHub blob API](https://docs.github.com/en/rest/git/blobs)
- [Streamlit deferred downloads](https://docs.streamlit.io/develop/api-reference/widgets/st.download_button)
- [Streamlit file uploads](https://docs.streamlit.io/develop/api-reference/widgets/st.file_uploader)

## Verification

182 focused unittest methods passed. They cover actual Word generation, a 35-patient ZIP, preserved individual review, source and settings changes, protected access, actual PDF assembly, service imports, trigger matching, encryption, cooldown boundaries, concurrent writes, uncertain writes and final clinical release checks. The storage tests use actual Fernet encryption with fake GitHub responses, including encrypted assets larger than 1 MB.

The existing 64 chronic-diagnosis and note-integration tests are included in that total. All 174 Python files compile. Comparison with the base commit confirms that the note engine, original 25 Word templates, PCA code and PICU Face Page renderer are unchanged.

After confirming that the source line is `Hospital Service:`, the 16 focused service-import and education-matching tests were rerun and passed. The existing label already works through import, saved service matching and the handoff display. This clarification changes the upload instructions only. All application files remain identical to the verified v6.152 build.

A separate synthetic 25-patient PDF was rendered and visually checked. It contained one face page, one portrait education page and 25 patient pages in that order.

The validation environment does not have Streamlit or pytest installed. UI callback tests use test-only widget adapters. The checks did not use a live browser, write to GitHub, or deploy this update. `VERIFICATION_6152.json` records the scope and results.

Prepared December 10, 2026.
