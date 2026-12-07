# PICU Handoff 6.140

## Install

This update applies to version 6.139. Extract the ZIP and copy its files into
your existing app folder, replacing the matching files and preserving the
tests subfolder. The runtime files are app.py, demographics.py and error_store.py.

Restart Streamlit and confirm Version 6.140. Open the affected patient and
paste the complete Epic handoff again, then create and save the refreshed
handoff. Reimporting is required because the earlier import skipped the
weight section. A restart alone does not recover a value that was never saved.

This is a tested source update. It has not been deployed to the running app.

## Corrected behavior

The app already supported repeated Dosing Weight and Dosing labels. The
failure came from the verbal-order comment after an otherwise valid weight.
The prior parser treated that comment as unrecognized text and rejected
the weight section.

The parser now accepts affirmative documentation such as:

```text
Dosing Weight:
Dosing Weight
 Dosing
 9.5 kg   Verbal orders from CT Surg PA SYNTHETIC_PROVIDER to input med dose weight
 11 days ago
```

It stores 9.5 kg as dosing weight and keeps a separately recorded 10.3 kg
measured weight in the measured-weight field. The comment and relative age
are excluded from the displayed weight.

The new comment rule rejects a second weight, invalidating wording, and
unrecognized text. Missing dosing weight remains blank internally and
displays as none. It does not substitute the measured weight or infer a
weight from a medication dose.

## Validation

The complete uploaded Epic example imported with no errors and no skipped
sections. Its dosing weight and measured weight were verified in the parsed
record, text output and generated PDF.

All 30 added regression cases passed. They cover the reported format,
clipboard line endings and whitespace, reimport after a previous warning,
measured and dosing weights remaining separate, missing or invalid values,
conflicting weights, and text, HTML and PDF output.

The existing selected test suite was run against both versions:

| Version | Passed | Failed |
|---|---:|---:|
| Original 6.139 | 287 | 6 |
| Updated 6.140, including 30 new cases | 317 | 6 |

The same six existing tests fail in both versions. Five exercise older
schema-6/8 archive fixtures, and one checks a prior sedation-display
expectation. This update introduces no new failures in the selected suite.
These results are not a claim that the app's entire historical test suite
passes. Live Streamlit deployment was not tested.

Runtime source files were checked against the current 6.139 source before
editing. Only the dosing-weight parser and version identifiers changed.
The package contains synthetic test data. The uploaded clinical text is
not included.
