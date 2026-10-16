# Sewa Setu for AI assistants: design note

Any AI assistant can now help a citizen apply for the Old Age Pension and follow it up, and a block
officer's assistant can work her queue, through two MCP servers on the portal's own sign-in. Live at
`https://34-133-208-57.sslip.io` (citizen: `/mcp/citizen`, officer: `/mcp/officer`, evals: `/eval-dashboard/`).

## The three decisions that mattered most

**1. The portal stays the only rulebook.** Neither MCP server contains a business rule. Every
application goes through the portal's own `validate_application()` and `create_application()`, so
the assistant can never admit an application the web form or counter would refuse, and both
channels write the same record (an application made in Claude Code appears in the department's admin
screen, and vice versa). Where the portal was looser than a paper form, I tightened that one shared
validator (IFSC, gender, marital status required; names and dates sanity-checked), so the web form
got stricter too. The pilot limit (assistant applications only for Sonari and Dhemaji Pathar) is
portal configuration, not assistant behaviour.

**2. Two doors for two audiences.** Citizens and officers get separate endpoints, separate tool lists
and separate tokens: a token is minted for one endpoint (RFC 8707) and refused at the other, so a
citizen's assistant cannot even see `decide`. The citizen's mobile number comes only from the
sign-in, never from a tool argument, so nobody applies on someone else's number. Officers see only
their own blocks, decide one case at a time, must give a reason, and the decision is recorded
against their own name (named officer accounts replaced the single shared `admin`). Anything an
applicant typed is handed to the officer's assistant marked as data, and instruction-like text is
flagged.

**3. The person confirms, the code enforces, and sign-ins end.** Submission needs a confirmation code
that hashes the exact details read back, plus an explicit declaration; if anything changes, the code
is stale. My first real test in Claude Code showed why the read-back matters: the assistant silently
dropped a digit from a bank account, and the masked read-back ("ending in 5009") looked right. The
read-back now shows the full number with its digit count, and the tool tells the assistant to pass
numbers exactly as spoken; the rerun stored all 13 digits. Approvals are blocked for applicants who
were under 60 and for a second pension to the same person and bank account. Every call re-checks
that the sign-in is still live, so ending it on a kiosk takes effect at once (the assistant gets a
401 and asks the person to sign in again), and `sign_out` clears the unsent draft.

## What I would do differently with more time

**Check the age proof itself.** Today the system checks that a real JPG, PNG or PDF of an accepted
document type is attached, not that it proves the age; a counter clerk would look at it. None of the
100,000 existing records has a proof on file at all. I would verify voter IDs and birth certificates
against the issuing registries (or DigiLocker) and have the officer view show the match.

## Interpretations I made

- "Only a subset of blocks": the assistant channel is open for Sonari (the Director's story) and
  Dhemaji Pathar; everyone else is pointed to the web form or counter, which stay open everywhere.
- The nightly deemed-approval job is statutory, so I did not change it; I report what it does.
- The simulated SMS inbox stays public, because testers need it to read OTPs; in production it
  would be the telecom.
- Kiosk privacy: the server ends the session and clears the draft, but an assistant app keeps its
  own chat history. The server tells it not to repeat the person and to start a new conversation;
  "one chat per person" belongs in CSC operator guidelines.

## What the data and the evals showed

- 2,858 live pensions went to people who were under 60 on the day they applied (643 are still under
  60 today); 16,576 records share one invalid IFSC; no record has an age proof on file.
- On first boot the deemed-approval job approved all 700 pending applications at once, including 9
  under-age ones. Repeat applications for one person from different mobiles are each deemed approved
  if nobody acts: a double pension with no human involved.
- The Flask secret key shipped in the handout, so admin sessions could be forged; secrets now come
  from the server's environment.
- Evals: [N] invented people (citizens and officers), each checked in the database. First automated
  run [X of N]; after changes [Y of N]. Found and fixed: the dropped bank digit, a kiosk assistant
  repeating the previous person's name, and a wrong claim about which blocks are served.
