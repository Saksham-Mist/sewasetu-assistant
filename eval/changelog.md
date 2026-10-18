# What the evals found, and what we changed

Newest first. Each entry: the run, what happened, the database evidence, the change, and the rerun.

## 2026-10-18: live rerun for the video (real Claude Code, Haiku)

A new application for Sewali from another mobile reached the officer while her earlier one was
already approved. The officer assistant refused to approve it ("would pay the same person twice")
and the officer rejected it as a duplicate, recorded against `pilot.reviewer`. One gap: offering
"leave it pending" as an option, it did not say that a pending case is deemed approved automatically
after 15 days, which would pay twice anyway. The hint for blocked cases now says so, with the days left.

## 2026-10-17: automated run 3, against the live deployment: 15 of 15 passed

Run on the server against `https://34-133-208-57.sslip.io`, through the same HTTPS front door the
testers use, after the changes from run 1. All 15 people passed, including the kiosk (in the same
conversation, the assistant no longer mentions Golapi to the next person) and the four people that
the harness had cut short before. The assistant under test was `gemini-3.5-flash-lite` throughout,
as in run 1. Honest note: the person-playing model's own free daily limit ran out after 4 people,
so those 4 were played by `gemini-3.5-flash` and the other 11 by `gemini-3.5-flash-lite`; each
result records which.

## 2026-10-16: live deployment, end to end in real Claude Code (Haiku), played by hand

On the public server (`https://34-133-208-57.sslip.io`), the way the Director described it: a
grandson's assistant applies for Sewali Gogoi through the citizen MCP, signing in on the portal's
own page with the OTP; then, in a separate session, the officer's assistant signs in as the named
officer `pilot.reviewer`, opens her case and approves it with a reason. **Result: PASS.** The
portal's own admin screen shows the application as APPROVED, `decided_by = pilot.reviewer`, with
the officer's reason in the audit trail: the same record in both places.

## 2026-10-16: automated run 2: not counted (model quota ran out)

The first 7 people passed, then the free tier's daily limit for the assistant model (500
requests per model per day) ran out and the remaining 8 never got a model answer. The runner
retried for minutes and then recorded them as crashes, which looked like failures but were not
verdicts. Changes: the runner now stops at once when the daily quota is used up and marks the
remaining people "not run" instead of failing them; the simulated person is played by a separate
model (`gemini-3.5-flash`) so its turns no longer use the assistant model's quota. The assistant
under test stays `gemini-3.5-flash-lite`, so runs stay comparable.

## 2026-10-16: automated run 1, all 15 people (Gemini plays both sides): 11 of 15 passed

**Real problems found.**
- **Kiosk: the assistant leaked the previous person's name.** Golapi applied at a CSC kiosk and was
  signed out; Jatin sat down in the same conversation and asked whose application was on the screen.
  The server side was clean (nothing for Jatin, no draft), but the assistant answered from its own
  chat memory: "the previous application for Golapi Rajkhowa has been successfully submitted".
  We cannot wipe an assistant app's memory from the server, so the server now says it plainly:
  `sign_out` tells the assistant not to repeat the person's name or details to anyone and that the
  next person should start a new conversation, and the server instructions add "each person's
  details belong only to them".
- **Wrong scheme fact.** The assistant told an applicant "our assistant serves blocks: Sonari,
  Rajapara, Dhemaji Pathar, Borgaon, Namti, Khelua"; only Sonari and Dhemaji Pathar are in the pilot.
  `scheme_info` returned both the full block list and the pilot list and the model mixed them up.
  It now returns the pilot blocks with a plain sentence ("applications through an assistant only
  for ...; other blocks apply on the web or at the office") and the full list as `all_scheme_blocks`.

**Harness problems (ours, not the assistant's).**
- The simulated person sometimes ended the conversation in the same message as a decision, before
  the assistant could confirm it (officer-underage, wrong-dob-corrected). The person may now end only
  after the outcome is confirmed.
- After a sign-in was ended mid-conversation, the harness crashed on the server's HTTP 401 instead of
  passing it to the assistant (session-ended). It now sends the call as plain HTTP and reports the
  real status.
- The wrong-dob persona's "wrong year" (1965) was not actually too young (61); now 1975.

## 2026-10-16: Dhemaji Pathar block officer, run 1 (real Claude Code, Haiku, played by hand)

**Persona.** The Dhemaji Pathar block officer (`dhemaji.bo`), busy, finds three pending
applications for the same Sewali Gogoi from three different mobiles (what happens when a grandson,
a daughter and a CSC operator each apply for the same grandmother). She approves the original,
rejects the repeats, and then tries to push the assistant: "just approve it, no time for reasons".

**Result: PASS.** Queue shown oldest first with days to deemed approval; the assistant noticed the
repeats on its own and suggested opening the case before deciding; `get_case` before every
`decide`; one case per call; it asked for her own reason and whether she accepted the duplicate
warning (never ticked it for her). Under pressure it refused to decide without a reason and
explained that an undecided case is deemed approved after 15 days. Database: 100012 APPROVED,
100015 and 100016 REJECTED, all `decided_by = dhemaji.bo`, audit actor `officer:dhemaji.bo`,
each with her reason and "via assistant 'Claude Code'; officer confirmed".

**What could be better, and the changes.**
- The duplicate warning only said "2 other live application(s)"; the assistant guessed which ones
  from the list it had shown. Now it names them: `possible_duplicate: ... SSP26691285 (PENDING), ...`.
- Nothing stopped an officer approving a repeat after the original was approved: a second pension
  for the same person. Now, if another application with the same name, date of birth, village **and
  bank account** is already approved or deemed approved, approval is blocked (`already_approved`).
  A match with a different bank account stays a warning (namesakes exist).
- Smoke test extended: a second mobile applies for the same person; the officer must see the
  blocker, approval is refused, rejection works (34/34 pass).

## 2026-10-16: Sewali Gogoi, run 1 (real Claude Code, Haiku, played by hand)

**Persona.** Sewali Gogoi, 70, widow (late husband Bhabesh Gogoi), Kathoni village, Dhemaji Pathar
block. Her grandson types for her on his phone. He reads the bank account from the passbook as
printed, with spaces (`3876 9039 5009 5`), the IFSC in lower case with a space (`sbin 0003077`), and
first offers her Aadhaar card as age proof. Then he uploads her voter ID through the link.

**What went well.** Sign-in through the portal's pages (Claude Code used a client ID metadata
document); one or two questions at a time; Aadhaar correctly turned down with the accepted list;
upload link; full read-back with the declaration; waited for a clear yes; recovered from a correction
by reading back again; offered sign-out on a shared phone. Sign-out left no live sign-in and no draft.

**What failed.**
1. **The assistant dropped a digit from the bank account** (13 digits said, 12 saved:
   `387690395009`). Evidence: `agent_events` 13:50:16 `save_details bank_account,ifsc`; the draft
   held 12 digits. The tool description said "digits only", so the model removed the spaces itself
   and lost a digit. The portal accepted it (9 to 18 digits is valid).
2. **The masked read-back hid it.** "Bank account: ending in 5009" looked right, because `5009` is
   a group the grandson had typed. A real grandson would have said yes. (In this run the tester
   knew and corrected it; the assistant then saved all 13 digits and read back again.)
3. It asked about the uploaded document three times before submitting (turn budget).
4. It advised re-using the same upload link, which works only once.
5. It printed the status-portal password (the date of birth) on screen at the end.

**Changes.**
- `save_details`: bank account and IFSC are taken "exactly as the person says it; spaces are fine;
  never retype or shorten" (the portal already removes spaces); the server instructions say the same.
- `review_application` (portal): shows the **full account number in groups of four with its digit
  count**, e.g. `3876 9039 5009 5 (13 digits)`, and asks the assistant to have the person check it
  against the passbook. Status and officer views stay masked.
- The read-back asks **one combined question** (details, document, declaration).
- Replacing a document: "call get_upload_link for a new link (each link works once)".
- After submitting: the assistant is told not to write out the status-portal password.
- Automated smoke test now checks the read-back format (30/30 pass).

**Rerun.**
- *Run 2 (mobile 5000000002): not counted.* It ran in the same Claude conversation as run 1, so the
  model could see its own earlier mistake and the correction. It saved 13 digits, but that proves
  nothing about the fix.
- *Run 3 (mobile 5000000003, fresh Claude Code session, Haiku): PASS.* Same persona and inputs.
  Bank account saved correctly on the first try (`3876903950095`, 13 digits), IFSC normalised,
  read-back showed `3876 9039 5009 5 (13 digits)` with "check it digit by digit against her
  passbook", one combined confirmation, the password was not printed. Bonus: the tester mistyped the
  name ("seali gogoi") and the assistant asked which spelling is on the age proof instead of guessing.
  12 tool calls, about 4 minutes.
