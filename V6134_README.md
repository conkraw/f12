# PICU Handoff 6.134

## Level of Care

The demographic display uses these abbreviations:

| Imported description | Display |
| --- | --- |
| Intensive Care | ICU |
| Intermediate Care | PIMCU |
| Med Surg | Med Surg |

Matching ignores letter case and extra whitespace. Other level-of-care
descriptions keep their wording. Trailing numeric bracket codes are omitted.
The original imported description remains stored, so existing saved handoffs
use the shorter display automatically without another import.

## MRSA Screen

The result and its collection date appear on a separate line below the label:

```text
MRSA Screen:
Not Detected [MM/DD/YYYY]
```

Clear negative wording, including Negative, Not Detected, and MRSA-prefixed
negative results, displays as `Not Detected`. The newest included result
across MRSADNA and MRSANPADM supplies both the result and date. An older
positive result is not repeated when the newer screen is negative.

Positive, pending, and qualified result text retains its source wording.
Recorded collection times remain present when supplied. The source laboratory
rows remain intact. The display is shared by the app, text, HTML, and PDF.

## Install

Extract PICU_Handoff_v6_134_Update.zip and copy its contents into the existing
conkraw/f12 repository, replacing corresponding files while preserving the
templates and tests folders. Keep the current Streamlit Secrets. Restart
Streamlit and confirm Version 6.134, then reopen or print the handoff.

This cumulative package updates an installed version from 6.120 through
6.133. It includes the earlier note medication formatting, hypothyroidism,
critical-care-time phrase, and ROS alignment changes. It is an update for the
existing app and does not deploy the running Streamlit app by itself.

## Verification

All 165 focused demographic, MRSA, PDF cache, and integration tests passed.
Both supplied examples imported successfully and produced one-page PDFs.
Their rendered layouts were reviewed for the new labels, line breaks, and
absence of clipping. The examples are excluded from the update package.

See VALIDATION_DEMOGRAPHICS_6134.txt and BUILD_MANIFEST_6134.json for details.
