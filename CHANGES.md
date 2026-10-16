# Changes to the portal

Baseline: the handout as received (first commit, `f9ec231`).
The portal stays the system of record. Every change to its behaviour is listed here
with the reason, so a reviewer can see exactly what differs from what the department shipped.

| # | Area | Change | Why |
|---|------|--------|-----|
| 1 | Validation (`validate_application`) | IFSC, gender and marital status are now required; gender and marital status must be one of the form's own options | A paper form would not be accepted with these blank, and payment fails without an IFSC. The web form gets the same rule because both channels share this function |
| 2 | Validation | Full name must be at least 2 characters with no digits or symbols (letters in any script, spaces, `.` and `'` allowed) | Stops junk or instruction-like text in the name field; Assamese/Bangla/Hindi names stay intact |
| 3 | Validation | Date of birth giving an age above 110 is refused with "please re-check it" | Catches typos such as 1906 for 1960 |
| 4 | Web upload | Uploaded filename is passed through `secure_filename()` | The original trusted the browser's filename, so a name like `../../x.pdf` could write outside the upload folder |
| 5 | Web submit | A `UniqueViolation` on insert is caught and shown as "an application already exists" | Prepares for the database-level one-live-application-per-mobile index (added with the agent API) |
| 6 | Config | `DB_HOST`, `DB_PORT`, `SMS_GATEWAY_URL`, `UPLOAD_DIR`, `LOG_DIR` can be set by environment variable; `app.ini` values remain the defaults | Lets the same image run locally and on the server without editing config files |
| 7 | Assistant channel | Applications through an AI assistant are accepted only for the pilot blocks in `app.ini` `[agent] pilot_blocks` (Sonari, Dhemaji Pathar; `AGENT_BLOCKS` env overrides). Officers using the assistant see only pilot-block cases. The web form and counter are unchanged for all six blocks | The Director asked for the assistant to work for a subset of blocks first. Our interpretation: limit the new channel, never the existing ones |
