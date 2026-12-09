# PICU Handoff 6.150

## PCA display

Morphine and hydromorphone medications explicitly labelled PCA now display the
recorded settings beneath the full medication name and concentration:

```text
morphine 50 mg/50 mL (1 mg/mL) PCA syringe
Dose: 1.5 mg
Lockout Interval: 15 min
Basal Rate: 2.045 mg/hr
```

Dose is the documented Patient Bolus Dose. The importer reads the named
MORPHINE PCA and HYDROMORPHONE PCA sections inside the existing AH Active Orders
block. It links each set of settings to the matching active PCA medication
title and the corresponding included medication row. It does not calculate
settings from concentration, body weight, an ordinary opioid dose, or an
administration rate.

Explicit zero values and decimal precision are preserved. Missing, conflicting,
or unusable values display UNK. A blank hydromorphone section does not borrow
morphine values. Multiple ambiguous PCA orders do not share one set of settings.

The same line layout is used in the medication editor and handoff text, HTML,
and PDF. A manual medication category still receives the PCA format. Existing
custom handoff wording remains authoritative. The new format applies only to
the two named PCA medications. Ordinary scheduled, PRN, and infusion formatting
continues through its existing path.

Recorded stopped, paused, held, and other non-running administration labels
retain their existing status and timestamp beside the PCA title.

The settings are saved in the Active Orders snapshot. Replacing or rejecting
that snapshot clears its old PCA values. A new medication import without AH
also clears retained PCA settings. An unrelated partial import retains the
existing snapshot. A PCA settings change refreshes the prepared PDF and cache.

## Install

This cumulative update applies to the existing version 6.141 or later app and
includes the earlier face-page and medication display changes. It is not a
standalone application.

Extract the ZIP and copy all runtime Python files into the app folder,
replacing matching files. Include the new pca.py beside app.py and
active_orders.py. Restart Streamlit and confirm Version 6.150.

Re-paste the current handoff for patients with PCA orders after installing.
The earlier app did not save the new AH settings, so they need to be imported
once before printing. Keep the MORPHINE PCA and HYDROMORPHONE PCA sections
inside the paired AH dividers, after the Active Orders list, as in the supplied
format. Then prepare and print the handoffs again.

No new dependencies are required. The package has not been installed in the
running app. Patient paste content and patient records are not included.

## Verification

All 159 focused tests passed: 34 PCA parsing and linkage tests, 7 import and
persistence tests, 9 PCA print tests, and 109 existing face-page and Active
Orders tests.

The build manifest records the completed checks, source commit, included files,
and SHA-256 hashes. Verification covers parsing, saved-model persistence,
replacement of old settings, both opioid PCA forms, explicit zero, unknowns,
HTML escaping, PDF line breaks, and settings-only cache invalidation.

The supplied handoff was checked in memory through the real import and save
paths, text, HTML, direct PDF, and cached PDF. The medication concentration and
the recorded settings were retained. The individual handoff remained one page.
All new test fixtures use synthetic data.

The full pytest suite was not run because pytest is unavailable in this
environment. Focused tests use Python's unittest runner. Browser printing and a
live Streamlit deployment were not tested.
