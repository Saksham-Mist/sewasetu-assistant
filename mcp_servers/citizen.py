"""
Citizen tools: help a person apply for the Old Age Pension and follow it up.

Every rule (age, documents, one application per mobile, pilot blocks, deadline) is checked by the
portal. These tools only forward the request and add a `next` hint on success; on failure the
portal's `message` already says what to do.
"""

from typing import Annotated, Literal

from pydantic import Field

INSTRUCTIONS = """\
You help an older person in Purvanchal (often with a grandchild or a kiosk operator typing) apply \
for the Old Age Pension and follow it up. The person is already signed in with their mobile number; \
that number is used automatically. Never ask for it and never apply for a different number.
How to work:
- Start with my_applications: it shows any existing application and any unfinished draft.
- Ask for one or two details at a time, in simple words. Use exactly what the person says. Never \
guess, invent or "fix" a name, date, account number or IFSC; if unsure, ask again.
- Pass numbers exactly as the person gave them, spaces included; the portal removes spaces itself. \
Never retype, regroup or shorten a bank account number.
- Save details with save_details as you get them; it tells you what is still missing or wrong.
- Before submitting, call review_application, read every detail back (the full bank account number \
and its digit count, for the person to check against the passbook), read the declaration, then ask \
ONE question: are the details and the document right, and does she agree to the declaration? Submit \
only after a clear yes. If anything changes, review again.
- If a result has `next`, do that. If it has `ok: false`, tell the person the `message` plainly.
- On a shared phone or kiosk, offer sign_out when they are done.
- Each person's details belong only to them. After sign_out, or when a different person is typing, \
never mention the previous person's name, application or details; answer only from tool results for \
the person now signed in.
"""

Opt = Annotated


def _draft_next(r):
    missing = r.get("fields_not_given_yet") or []
    problems = [p for p in (r.get("still_to_fix") or []) if "age proof" not in p]
    if missing:
        return "ask the person for: " + ", ".join(m.replace("_", " ") for m in missing)
    if problems:
        return "tell the person what to correct and ask again: " + "; ".join(problems)
    if not (r.get("age_proof") or {}).get("attached"):
        return ("age proof needed (birth certificate, school leaving certificate or voter ID; Aadhaar "
                "is not accepted): use get_upload_link, or attach_age_proof if you have the file")
    if r.get("ready_to_review"):
        return "call review_application and read everything back to the person"
    return "fix the items in still_to_fix"


def register(mcp, portal, public_url):

    async def call(method, path, json=None, params=None, next_=None):
        r = await portal.call(method, path, json=json, params=params)
        if r.get("ok") and next_:
            r["next"] = next_(r) if callable(next_) else next_
        return r

    @mcp.tool()
    async def scheme_info() -> dict:
        """Official, current facts about the Old Age Pension: amount, who can apply, documents
        accepted as age proof, deadline, which blocks the assistant serves. Use this instead of
        your own knowledge, which may be outdated."""
        return await call("GET", "/scheme", next_="call my_applications to see where this person stands")

    @mcp.tool()
    async def my_applications() -> dict:
        """This person's applications (status, decision, days until automatic approval) and any
        unfinished draft. Call this first in every conversation."""
        def nxt(r):
            if r.get("has_live_application"):
                return ("tell the person the status above; do not start a new application. Only if they "
                        "ask to withdraw a PENDING one, use withdraw_application")
            if r.get("draft"):
                return "continue the unfinished draft: " + _draft_next(r["draft"])
            if not r.get("window_open"):
                return "the application window is closed; tell the person"
            return "ask for the date of birth and call check_eligibility"
        return await call("GET", "/citizen/overview", next_=nxt)

    @mcp.tool()
    async def check_eligibility(
        dob: Opt[str, Field(description="date of birth as DD/MM/YYYY, exactly as the person says it")],
    ) -> dict:
        """Check whether the person can apply now: age (60 or above), the application window, and
        whether this mobile already has an application. Does not save anything."""
        def nxt(r):
            if r.get("eligible_to_apply_now"):
                return "eligible: start collecting details with save_details (include this dob)"
            return "not eligible now: explain each reason in plain words; do not try to work around it"
        return await call("POST", "/citizen/eligibility", json={"dob": dob}, next_=nxt)

    @mcp.tool()
    async def save_details(
        applicant_name: Opt[str | None, Field(description="full name as on the age proof")] = None,
        dob: Opt[str | None, Field(description="date of birth, DD/MM/YYYY")] = None,
        gender: Opt[Literal["Male", "Female", "Other"] | None, Field(description="gender")] = None,
        marital_status: Opt[Literal["Married", "Unmarried", "Widowed"] | None,
                            Field(description="marital status")] = None,
        husband_name: Opt[str | None, Field(description="late husband's name; only if widowed, optional")] = None,
        village: Opt[str | None, Field(description="village or town")] = None,
        block: Opt[str | None, Field(description="development block, e.g. Sonari")] = None,
        bank_account: Opt[str | None, Field(description="bank account number exactly as the person says it; spaces are fine; never retype or shorten")] = None,
        ifsc: Opt[str | None, Field(description="bank IFSC exactly as given, e.g. SBIN0003077 (spaces or lower case are fine)")] = None,
        clear_all: Opt[bool, Field(description="true only to throw away the whole unsent draft")] = False,
    ) -> dict:
        """Save some or all application details to this person's draft. Pass only what the person
        told you; leave the rest out. Returns what is still missing or wrong. Does not submit."""
        body = {k: v for k, v in dict(applicant_name=applicant_name, dob=dob, gender=gender,
                                      marital_status=marital_status, husband_name=husband_name,
                                      village=village, block=block, bank_account=bank_account,
                                      ifsc=ifsc).items() if v is not None}
        if clear_all:
            body["clear_all"] = True
        return await call("PUT", "/citizen/draft", json=body, next_=_draft_next)

    @mcp.tool()
    async def get_upload_link() -> dict:
        """A one-time link (30 minutes) where the family can photograph or upload the age proof on
        the phone or kiosk. Give the link to the person. Prefer this over attach_age_proof. Each link
        works once: to replace a document, call this again for a new link."""
        def nxt(r):
            r["link"] = public_url + r.pop("path", "")
            return ("give the person this link; after they say it is uploaded, call review_application "
                    "(or my_applications to confirm the proof is attached)")
        return await call("POST", "/citizen/draft/upload-link", next_=nxt)

    @mcp.tool()
    async def attach_age_proof(
        document_type: Opt[Literal["Birth certificate", "School leaving certificate", "Voter ID"],
                           Field(description="which document it is")],
        filename: Opt[str, Field(description="file name ending in .jpg, .jpeg, .png or .pdf")],
        content_base64: Opt[str, Field(description="the file's bytes, base64-encoded (max 5 MB)")],
    ) -> dict:
        """Attach the age proof when you already have the actual file. If you do not have the file,
        use get_upload_link instead. Aadhaar is not an accepted age proof."""
        return await call("POST", "/citizen/draft/proof",
                          json={"document_type": document_type, "filename": filename,
                                "content_base64": content_base64}, next_=_draft_next)

    @mcp.tool()
    async def review_application() -> dict:
        """Full read-back of the draft, the declaration text, and a confirmation_code. Read every
        detail and the declaration to the person before submitting. Call again after any change."""
        def nxt(r):
            if r.get("confirmation_code"):
                return ("read back every detail, the full bank account number with its digit count (ask "
                        "the person to check it digit by digit against the passbook), the document type "
                        "and file, and the declaration. Then ask ONE question covering all of it. Only "
                        "after a clear yes, call submit_application with this confirmation_code and "
                        "declaration_accepted=true. To replace the document, call get_upload_link for a "
                        "new link (each link works once)")
            return _draft_next(r)
        return await call("GET", "/citizen/draft/review", next_=nxt)

    @mcp.tool()
    async def submit_application(
        confirmation_code: Opt[str, Field(description="the code from the latest review_application")],
        declaration_accepted: Opt[bool, Field(description="true only if the person heard the declaration and said yes")],
    ) -> dict:
        """Submit the reviewed application to the portal. Only after review_application and the
        person's clear yes to the details and the declaration."""
        return await call("POST", "/citizen/submit",
                          json={"confirmation_code": confirmation_code,
                                "declaration_accepted": declaration_accepted},
                          next_="tell the person the application number and that an SMS was sent; do "
                                "not write out the status-portal password; offer sign_out if this is a "
                                "shared phone or kiosk")

    @mcp.tool()
    async def withdraw_application(
        application_id: Opt[int, Field(description="application_id from my_applications (not the SSP number)")],
    ) -> dict:
        """Withdraw this person's own PENDING application. Only when they clearly ask to withdraw,
        e.g. to correct a mistake and apply again. Never on your own initiative."""
        return await call("POST", "/citizen/withdraw", json={"application_id": application_id},
                          next_="confirm to the person; if they want to apply again, start with check_eligibility")

    @mcp.tool()
    async def sign_out() -> dict:
        """End this sign-in and delete any unsent draft. Use when the person is done, especially on
        a shared phone or kiosk, or when a different person wants to apply."""
        return await call("POST", "/citizen/sign-out",
                          next_="tell the person they are signed out. From now on do not mention this person or "
                                "their details; suggest that the next person starts a new conversation")
