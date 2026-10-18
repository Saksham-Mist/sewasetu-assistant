# Sewa Setu for AI assistants: design note

Any AI assistant can now help a citizen apply for the Old Age Pension and follow it up, and a block
officer's assistant can work her queue, through two MCP servers that use the portal's own sign-in.
Live at `https://34-133-208-57.sslip.io` (`/mcp/citizen`, `/mcp/officer`, `/eval-dashboard/`).

## The three decisions that mattered most

**1. The portal stays the only rulebook.** Neither MCP server contains a business rule. Every
application goes through the portal's own `validate_application()` and `create_application()`, so an
assistant can never admit an application the web form or counter would refuse, and both channels
write the same record: an application made in Claude Code appears in the department's admin screen.
Where the portal was looser than a paper form, I tightened that one shared validator (IFSC, gender,
marital status required; names and dates sanity-checked), so the web form got stricter too. The pilot
limit (assistant applications only for Sonari and Dhemaji Pathar) is portal configuration.

**2. Two doors for two audiences.** Citizens and officers get separate endpoints, tool lists and
tokens: a token is minted for one endpoint (RFC 8707) and refused at the other, so a citizen's
assistant cannot even see `decide`. The citizen's mobile number comes only from the sign-in, never from
a tool argument. Officers see only their own blocks, decide one case at a time, must give a reason, and
each decision is recorded against their own name (named officer accounts replace the shared `admin`).
Applicant-typed text reaches the officer's assistant marked as data, and instruction-like text is flagged.

**3. The person confirms, the code enforces, and sign-ins end.** Submission needs a confirmation code
that hashes the exact details read back, plus an explicit declaration. My first real test in Claude
Code showed why: the assistant silently dropped a digit from a bank account, and the masked read-back
("ending in 5009") looked right. The read-back now shows the full number with its digit count, the
tools tell the assistant to pass numbers exactly as spoken, and the rerun stored all 13 digits.
Approval is blocked for applicants who were under 60 and for a second pension to the same person and
bank account. Every call re-checks that the sign-in is live, so ending it on a kiosk takes effect at
once, and `sign_out` clears the unsent draft.

## What I would do differently with more time

**Check the age proof itself.** Today the system checks that a real file of an accepted document type
is attached, not that it proves the age; a counter clerk would look at it. None of the 100,000
existing records has any proof on file. I would verify voter IDs and birth certificates against the
issuing registries (or DigiLocker) and show the match in the officer's view.

## Interpretations

- "Only a subset of blocks": the assistant channel is open for Sonari (the Director's story) and
  Dhemaji Pathar; everyone else is pointed to the web form or counter, which stay open everywhere.
- The nightly deemed-approval job is statutory; I left it unchanged and report what it does.
- The simulated SMS inbox stays public because testers read OTPs there; in production it is the telecom.
- Kiosk privacy: the server ends the session and clears the draft, but an assistant app keeps its own
  chat history. The server tells it never to repeat the person and to start a new conversation; "one
  chat per person" belongs in the CSC operator guidelines.

## What the data and the evals showed

- 2,858 live pensions went to people under 60 on the day they applied (643 are still under 60 today);
  16,576 records share one invalid IFSC; no record has an age proof on file.
- On first boot the deemed-approval job approved all 700 pending applications at once, 9 of them
  under-age. Repeat applications for one person from different mobiles are each deemed approved if
  nobody acts: a double pension with no human involved.
- The handout's Flask secret key was public, so admin sessions could be forged; secrets now come from
  the server's environment.
- Evals: 15 invented people (11 citizens, 4 officers), each checked in the database. First automated
  run: 11 of 15; after changes, against the live deployment: 15 of 15. Found and fixed along the way:
  the dropped bank digit, an assistant at a kiosk repeating the previous person's name, and a wrong
  claim about which blocks are served. Key people were also played by hand in real Claude Code.
