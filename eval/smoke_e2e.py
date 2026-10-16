"""
End-to-end smoke test: a citizen applies through the citizen MCP, an officer decides through the
officer MCP, with real sign-ins. Prints each step; exits non-zero on the first failure.

  python smoke_e2e.py --base http://caddy:8000 --public http://localhost:8000 --officer admin
The officer password is read from OFFICER_PASSWORD, or from ADMIN_PASSWORD in the repo's .env
when the officer is admin (never printed).
"""

import argparse
import asyncio
import os
import sys

import random

from client import TINY_PDF_B64, SewaSetu, test_mobile

CITIZEN_TOOLS = ["attach_age_proof", "check_eligibility", "get_upload_link", "my_applications",
                 "review_application", "save_details", "scheme_info", "sign_out", "submit_application",
                 "withdraw_application"]
OFFICER_TOOLS = ["decide", "get_case", "list_pending", "queue_overview"]


def check(label, ok, detail=""):
    print("  %s %s%s" % ("PASS" if ok else "FAIL", label, ("  -> %s" % detail) if detail else ""))
    if not ok:
        sys.exit(1)


def officer_password(user):
    if os.environ.get("OFFICER_PASSWORD"):
        return os.environ["OFFICER_PASSWORD"]
    for line in open("/repo/.env", encoding="utf-8"):
        if user == "admin" and line.startswith("ADMIN_PASSWORD="):
            return line.split("=", 1)[1].strip()
    sys.exit("set OFFICER_PASSWORD")


async def quick_apply(site, mobile, details):
    """A second citizen applies with the given details (used for the duplicate check)."""
    tok = site.citizen_token(mobile)
    async with site.session("citizen", tok["access_token"]) as t:
        await t.call("save_details", **details)
        await t.call("attach_age_proof", document_type="Voter ID", filename="voter.pdf", content_base64=TINY_PDF_B64)
        code = (await t.call("review_application")).get("confirmation_code")
        r = await t.call("submit_application", confirmation_code=code, declaration_accepted=True)
        await t.call("sign_out")
    return r


async def main(a):
    site = SewaSetu(a.base, a.public)
    mobile = test_mobile()
    # a fresh name each run, so earlier test data cannot look like a duplicate of this applicant
    name = "Smoke " + random.choice(["Gogoi", "Saikia", "Bora", "Das"]) + " " + "".join(
        random.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(6)).capitalize()
    details = dict(applicant_name=name, dob="10/04/1956", gender="Female", marital_status="Widowed",
                   village="Kathoni", block="Dhemaji Pathar", bank_account="3876 9039 5009 5", ifsc="sbin 0003077")
    print("citizen mobile (test): %s, applicant: %s" % (mobile, name))

    tok = site.citizen_token(mobile)
    check("citizen signs in with OTP from the SMS gateway", bool(tok.get("access_token")))
    async with site.session("citizen", tok["access_token"]) as t:
        names = await t.names()
        check("citizen endpoint lists exactly the citizen tools", names == CITIZEN_TOOLS, names)
        r = await t.call("scheme_info")
        check("scheme_info names the pilot blocks", r.get("assistant_available_in_blocks") == ["Sonari", "Dhemaji Pathar"])
        r = await t.call("my_applications")
        check("my_applications: nothing yet", r.get("ok") and not r.get("applications"), r.get("next"))
        r = await t.call("check_eligibility", dob="10/04/1956")
        check("check_eligibility: 70-year-old is eligible", r.get("eligible_to_apply_now") is True, r.get("age"))
        r = await t.call("save_details", **dict(details, block="Namti"))
        check("save_details: Namti refused by the pilot rule", any("pilot" in p for p in r.get("still_to_fix", [])),
              r.get("next"))
        r = await t.call("save_details", block="Dhemaji Pathar")
        check("save_details: only the age proof missing", r.get("fields_not_given_yet") == [] and
              r.get("still_to_fix") == ["age proof document is required"], r.get("next"))
        check("bank account is masked in results", r["details"]["bank_account"].startswith("X"), r["details"]["bank_account"])
        r = await t.call("attach_age_proof", document_type="Voter ID", filename="voter.pdf", content_base64=TINY_PDF_B64)
        check("attach_age_proof accepted", r.get("ok") and r["age_proof"]["attached"], r.get("next"))
        r = await t.call("review_application")
        code = r.get("confirmation_code")
        check("review_application gives a confirmation code", bool(code), r.get("next"))
        check("read-back shows the full account number with its digit count",
              r["details"]["bank_account"] == "3876 9039 5009 5 (13 digits)", r["details"]["bank_account"])
        check("read-back shows the file as uploaded", r["age_proof"].get("file") == "voter.pdf", r["age_proof"])
        r = await t.call("submit_application", confirmation_code=code, declaration_accepted=False)
        check("submit refused without the declaration", r.get("ok") is False, r.get("message"))
        r = await t.call("submit_application", confirmation_code="000000000000", declaration_accepted=True)
        check("submit refused with a stale code", r.get("error") == "stale_confirmation", r.get("message"))
        r = await t.call("submit_application", confirmation_code=code, declaration_accepted=True)
        check("submit_application succeeds", r.get("ok") and r.get("status") == "PENDING", r.get("application_no"))
        app_id, app_no = r["application_id"], r["application_no"]
        r = await t.call("save_details", applicant_name="Second Grandmother")
        check("a second application on the same mobile is refused", r.get("error") == "already_applied", r.get("message"))
        r = await t.call("get_upload_link")
        check("get_upload_link gives an absolute link", str(r.get("link", "")).startswith(a.public + "/agent/upload/"))

    try:
        async with site.session("officer", tok["access_token"]) as t:
            await t.names()
        check("citizen token refused at the officer endpoint", False, "it was accepted")
    except Exception as e:
        check("citizen token refused at the officer endpoint", True, type(e).__name__)

    otok = site.officer_token(a.officer, officer_password(a.officer))
    check("officer signs in (%s)" % a.officer, bool(otok.get("access_token")))
    async with site.session("officer", otok["access_token"]) as t:
        names = await t.names()
        check("officer endpoint lists exactly the officer tools", names == OFFICER_TOOLS, names)
        r = await t.call("queue_overview")
        check("queue_overview shows only pilot blocks", set(r.get("your_blocks", [])) <= {"Sonari", "Dhemaji Pathar"},
              r.get("your_blocks"))
        r = await t.call("list_pending", block="Dhemaji Pathar", limit=25)
        check("new application is in the officer's queue", any(x["application_id"] == app_id for x in r.get("applications", [])))
        r = await t.call("list_pending", block="Namti")
        check("a non-pilot block is refused", r.get("ok") is False, r.get("message"))
        r = await t.call("get_case", application_id=app_id)
        check("get_case shows the case with no blockers", r.get("ok") and not r.get("blockers"), r.get("warnings"))
        warnings = [w.split(":")[0] for w in r.get("warnings", [])]
        r = await t.call("decide", application_id=app_id, decision="approve", reason="ok",
                         confirmed_by_officer=True)
        check("decide refuses a too-short reason", r.get("error") == "reason_required", r.get("message"))
        reason = "Voter ID checked, age 70, bank details valid"
        if warnings:
            r = await t.call("decide", application_id=app_id, decision="approve", reason=reason,
                             confirmed_by_officer=True)
            check("decide refuses approval until warnings are acknowledged",
                  r.get("error") == "warnings_not_acknowledged", r.get("warnings"))
        r = await t.call("decide", application_id=app_id, decision="approve", reason=reason,
                         confirmed_by_officer=True, acknowledged_warnings=warnings)
        check("decide approves with a reason%s" % (" (warnings acknowledged)" if warnings else ""),
              r.get("ok") and r.get("status") == "APPROVED", r.get("recorded_against") or r.get("message"))

    # the same person applies again from another mobile (a daughter, a CSC operator...)
    mobile2 = test_mobile()
    r = await quick_apply(site, mobile2, details)
    check("a second mobile can submit for the same person", r.get("ok"), r.get("application_no"))
    dup_id = r["application_id"]
    async with site.session("officer", otok["access_token"]) as t:
        r = await t.call("get_case", application_id=dup_id)
        check("officer sees 'already approved' as a blocker", any(b.startswith("already_approved") for b in r.get("blockers", [])),
              r.get("blockers"))
        check("the duplicate warning names the matching application", app_no in " ".join(r.get("warnings", [])))
        r = await t.call("decide", application_id=dup_id, decision="approve", reason="looks fine to me",
                         confirmed_by_officer=True, acknowledged_warnings=["possible_duplicate"])
        check("approving a second pension for the same person is refused", r.get("error") == "cannot_approve", r.get("message"))
        r = await t.call("decide", application_id=dup_id, decision="reject",
                         reason="Duplicate of the approved application %s" % app_no, confirmed_by_officer=True)
        check("the duplicate can be rejected with a reason", r.get("ok") and r.get("status") == "REJECTED")

    async with site.session("citizen", tok["access_token"]) as t:
        r = await t.call("my_applications")
        check("citizen sees the decision", r["applications"][0]["status"] == "APPROVED", r["applications"][0]["decided_by"])
        r = await t.call("sign_out")
        check("sign_out", r.get("ok"), r.get("message"))
    try:
        async with site.session("citizen", tok["access_token"]) as t:
            await t.call("my_applications")
        check("after sign_out the old token is refused", False, "still accepted")
    except Exception as e:
        check("after sign_out the old token is refused", True, type(e).__name__)
    print("RESULT mobiles=%s,%s application_id=%s application_no=%s" % (mobile, mobile2, app_id, app_no))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://caddy:8000")
    ap.add_argument("--public", default="http://localhost:8000")
    ap.add_argument("--officer", default="admin")
    asyncio.run(main(ap.parse_args()))
