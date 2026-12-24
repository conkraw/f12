PICU Handoff v6.171
HMPV display in Labs / Vitals

Install over v6.170
Copy app.py, labs.py and error_store.py together into the existing app
folder. Keep the other files in place. The tests folder is optional.
After the app reloads, reopen Labs / Vitals.

The viral panel row and default Display name now show HMPV, including
when you open an older saved handoff. A separate general lab entry
using the same Epic component also displays HMPV. The original Epic
code remains in the saved record. Custom display names are preserved.
The handoff and the Face Page retain their existing HMPV labels.

Testing
The 17 new checks and 25 prior HMPV checks passed. Four previously
failing checks still concern page counts, CAPD and legacy migration.
