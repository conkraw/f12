# PICU Handoff 6.131

## Level of Care in patient demographics

Section A now imports the explicitly labelled Level of Care value. The label
and value may be on the same line or on consecutive lines. Any descriptive
level name is accepted, without a predefined list. A trailing numeric code
in square brackets is removed.

For example, Intensive Care [3] displays as:

    Level of Care: Intensive Care

The line appears below Hospital Service in the demographic displays and in
the text, HTML, individual PDF, and combined PDF handoffs. It is saved with
the handoff. A blank value omits the line. A fresh section A replaces or clears
the prior value, while an update to another section retains it.

## Install

Copy every file from PICU_Handoff_v6_131_Update.zip into the existing app
repository, preserving the templates and tests folders. Keep the current
Streamlit Secrets. Restart Streamlit and confirm Version 6.131.

Re-paste the handoff including section A to populate Level of Care. Existing
saved handoffs remain compatible. This cumulative package includes the
earlier lab layout, device text, PT/OT, active orders, and CAPD audit updates.

The running app has not been deployed by this package. See
VALIDATION_LEVEL_OF_CARE_6131.txt and BUILD_MANIFEST_6131.json for validation.
