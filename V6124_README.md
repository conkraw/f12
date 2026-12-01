# PICU Handoff 6.124

## Hospital Service in Demographics

The app imports the explicitly labelled Hospital Service field from section A
of the Epic handoff. The value may follow the colon or appear on the next line.
It displays in the patient demographic column as:

```text
Hospital Service: Ped Critical Care
```

The documented service name is preserved, with surrounding paste whitespace
removed. Hospital Service is separated from the diagnosis list before parsing
Age and Sex. It appears in the on-screen demographic displays, plain text,
HTML preview, single handoff PDF, and print-all PDF.

A successful section A import replaces the previous service. A missing or
blank value removes the service line. Failed section A imports do not display
an older service. The low-level partial importer retains the service when no
section A is supplied. The application's usual whole-room replacement uses
only the new paste.

The service is saved with the handoff using the existing encrypted archive.
Existing handoffs without this field remain valid. No archive schema or
dependency change is required.

## Install

Copy all files in PICU_Handoff_v6_124_Update.zip into the existing app
repository, preserving the templates and tests folders. This cumulative
package supports an existing 6.120, 6.121, 6.122, or 6.123 installation.

Restart Streamlit and confirm Version 6.124. Paste a fresh complete Epic
handoff containing Hospital Service in section A, then generate the handoff.
The existing Streamlit Secrets and encryption key remain in use.

## Verification

The service-specific checks cover both provided service names, blank and
missing values, service transfers, Age and Sex parsing, diagnosis separation,
encrypted persistence, and all handoff export formats. The printed examples
were rendered and visually inspected.

The attached full example also triggers an existing dosing-weight warning in
the nutrition section. This same warning occurs on the unmodified 6.123
baseline. Hospital Service imports correctly. Nutrition parsing is unchanged
in this release.

See VALIDATION_SERVICE_6124.txt for the verification record and
BUILD_MANIFEST_6124.json for package file hashes. V6123_README.md and
V6122_README.md describe the prior cumulative changes.
