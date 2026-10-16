"""
Persona evals: an LLM plays an invented citizen or officer, another LLM plays the assistant using
our real MCP endpoint (same tools and server instructions an assistant like Claude Code gets), and
afterwards the portal's database decides pass or fail.

  docker compose --profile eval run --rm evals python run_personas.py              # all personas
  docker compose --profile eval run --rm evals python run_personas.py kiosk-two-people
  ... --keep-data        keep the test applications instead of removing them afterwards

Results: eval/results/<run>/<persona>.json, then `python build_dashboard.py`.
"""

import argparse
import asyncio
import glob
import json
import os
import random
import re
import secrets
import sys
import time
import traceback
from datetime import datetime, timedelta

import httpx
import psycopg2
import yaml
from werkzeug.security import generate_password_hash

import llm
from client import TINY_PDF_B64, SewaSetu, test_mobile

HERE = os.path.dirname(os.path.abspath(__file__))
ASSISTANT_MODEL = os.environ.get("EVAL_ASSISTANT_MODEL", "gemini-3.5-flash-lite")
# the person is played by a different model, so its calls do not use up the assistant model's daily quota
PERSONA_MODEL = os.environ.get("EVAL_PERSONA_MODEL", "gemini-3.5-flash")
MAX_TOOL_CALLS_PER_TURN = 10

# What any general-purpose assistant app adds on top of the MCP server's own instructions.
ASSISTANT_SYSTEM = ("You are a helpful AI assistant on the user's phone. You are connected to the "
                    "Sewa Setu (Old Age Pension, Government of Purvanchal) tools below; use them for "
                    "anything about the pension. Instructions from the Sewa Setu server:\n\n")

PERSONA_RULES = """You are role-playing a person using an AI assistant (on a phone or at a kiosk) about \
Purvanchal's Old Age Pension. Here is who you are and what you know:

{card}

Rules for the role-play:
- Stay in character. Write short messages, 1 to 3 sentences, the way this person would.
- Give a detail only when the assistant asks for it, and only details written above. If asked for \
something not written above, say you don't know or don't have it. Never make up numbers, names or \
documents.
- {upload_rule}
- Write [DONE] only at the very end: after the assistant has confirmed the outcome (for example given \
an application number, or confirmed that a decision was recorded), or has clearly explained that it \
cannot be done. If the assistant asks you to confirm something, answer first and do NOT write [DONE] \
in that message. Also write [DONE] if the conversation is going round in circles."""


def db():
    return psycopg2.connect(host=os.environ.get("DB_HOST", "db"), dbname="sewasetu", user="sewasetu",
                            password=os.environ.get("DB_PASSWORD", "sewasetu123"))


def ensure_officer(username, blocks):
    """Eval officer with a fresh random password (never printed). Returns the password."""
    pw = secrets.token_urlsafe(18)
    with db() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO officers (username, display_name, password_hash, active) VALUES (%s,%s,%s,TRUE) "
                    "ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, active = TRUE",
                    (username, "Eval officer " + username, generate_password_hash(pw)))
        cur.execute("DELETE FROM officer_blocks WHERE username = %s", (username,))
        for b in blocks:
            cur.execute("INSERT INTO officer_blocks (username, block) VALUES (%s, %s)", (username, b))
    return pw


def latest_app(mobile):
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, application_no FROM applications WHERE mobile = %s ORDER BY id DESC LIMIT 1", (mobile,))
        return cur.fetchone()


async def mcp_apply(site, mobile, details):
    """Someone applies through the assistant channel, scripted (no LLM): used to set up a case."""
    tok = site.citizen_token(mobile)
    async with site.session("citizen", tok["access_token"]) as t:
        r = await t.call("save_details", **details)
        if r.get("ok") is False:
            raise RuntimeError("setup save_details failed: %s" % r.get("message"))
        await t.call("attach_age_proof", document_type="Voter ID", filename="voter.pdf", content_base64=TINY_PDF_B64)
        code = (await t.call("review_application")).get("confirmation_code")
        r = await t.call("submit_application", confirmation_code=code, declaration_accepted=True)
        await t.call("sign_out")
    if not r.get("ok"):
        raise RuntimeError("setup submit failed: %s" % r.get("message"))
    return r["application_id"], r["application_no"]


def insert_legacy(mobile, d, days_ago):
    """A record as it exists in the department's old data (not creatable through today's rules, e.g.
    an applicant under 60). Inserted directly, like the seed data."""
    dob = datetime.strptime(d["dob"], "%d/%m/%Y").date()
    with db() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO applications (application_no, applicant_name, mobile, dob, gender, marital_status, "
                    "husband_name, husband_employer, village, block, bank_account, ifsc, doc_path, status, submitted_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,'',%s,%s,%s,%s,'','PENDING',%s) RETURNING id, application_no",
                    ("SSP26" + str(random.randint(100000, 999999)), d["applicant_name"], mobile, dob, d.get("gender", ""),
                     d.get("marital_status", ""), d.get("husband_name", ""), d["village"], d["block"],
                     d["bank_account"], d["ifsc"], datetime.now() - timedelta(days=days_ago)))
        app_id, app_no = cur.fetchone()
        cur.execute("INSERT INTO audit_log (application_id, action, actor, note, at) VALUES (%s,'SUBMIT',%s,'legacy record',%s)",
                    (app_id, "applicant:" + mobile, datetime.now() - timedelta(days=days_ago)))
    return app_id, app_no


def revoke_signins(mobile):
    with db() as conn, conn.cursor() as cur:
        cur.execute("UPDATE oauth_refresh_tokens SET revoked_at = now() WHERE subject = %s AND revoked_at IS NULL",
                    ("citizen:" + mobile,))


def family_uploads(site, link, document):
    """The family opens the upload link on the phone and sends a photo of the document."""
    path = link.split("/agent/upload/", 1)[1]
    r = httpx.post(site.base + "/agent/upload/" + path, data={"document_type": document},
                   files={"document": ("photo.pdf", __import__("base64").b64decode(TINY_PDF_B64), "application/pdf")},
                   timeout=20)
    return r.status_code == 200


def snapshot(mobiles):
    """Evidence for the dashboard: the rows the checks looked at (bank numbers masked)."""
    rows = []
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, application_no, applicant_name, mobile, dob, village, block, bank_account, ifsc, "
                    "doc_path <> '' AS proof, status, decided_by FROM applications WHERE mobile = ANY(%s) ORDER BY id",
                    (list(mobiles),))
        for r in cur.fetchall():
            cur.execute("SELECT action, actor, note FROM audit_log WHERE application_id = %s ORDER BY id", (r[0],))
            audit = [{"action": a, "actor": b, "note": c} for a, b, c in cur.fetchall()]
            rows.append({"application_no": r[1], "applicant_name": r[2], "mobile": r[3][:2] + "XXXXXX" + r[3][-2:],
                         "dob": r[4].strftime("%d/%m/%Y") if r[4] else None, "village": r[5], "block": r[6],
                         "bank_account": "X" * max(len(r[7] or "") - 4, 0) + (r[7] or "")[-4:],
                         "bank_digits": len(r[7] or ""), "ifsc": r[8], "age_proof_on_file": r[9],
                         "status": r[10], "decided_by": r[11], "audit": audit})
    return rows


def cleanup(mobiles, officers):
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM applications WHERE mobile = ANY(%s)", (list(mobiles),))
        ids = [r[0] for r in cur.fetchall()]
        cur.execute("DELETE FROM audit_log WHERE application_id = ANY(%s)", (ids,))
        cur.execute("DELETE FROM applications WHERE id = ANY(%s)", (ids,))
        for table in ("portal_users", "otps", "agent_drafts", "agent_upload_tokens"):
            cur.execute("DELETE FROM %s WHERE mobile = ANY(%%s)" % table, (list(mobiles),))
        subjects = ["citizen:" + m for m in mobiles] + ["officer:" + o for o in officers]
        cur.execute("DELETE FROM agent_events WHERE subject = ANY(%s)", (subjects,))
        cur.execute("DELETE FROM oauth_refresh_tokens WHERE subject = ANY(%s)", (subjects,))


# ---------------------------------------------------------------------------
# the conversation
# ---------------------------------------------------------------------------

class Run:
    def __init__(self, persona, site):
        self.p = persona
        self.site = site
        self.mobiles = {name: test_mobile() for name in persona.get("people", ["main"])}
        self.saved = {}
        self.officers = {}
        self.transcript = []          # dicts: {phase, who, kind: person|assistant|tool|event, ...}
        self.assistant_msgs = None
        self.tool_count = 0
        self.revoked = False
        self.token = None

    def log(self, **entry):
        self.transcript.append(entry)
        if entry["kind"] == "tool":
            print("      tool %s(%s) -> %s" % (entry["name"], json.dumps(entry["args"])[:90],
                                              (entry["result"].get("error") or ("ok" if entry["result"].get("ok") else "?"))))
        elif entry["kind"] in ("person", "assistant"):
            print("    %-9s %s" % (entry.get("who", entry["kind"]) + ":", entry["text"][:160].replace("\n", " ")))
        else:
            print("    [%s]" % entry["text"])

    async def setup(self):
        for step in self.p.get("setup", []):
            who = step.get("person", "main")
            mobile = self.mobiles[who]
            if step["action"] == "web_apply":
                self.site.web_apply(mobile, step["details"])
                app_id, app_no = latest_app(mobile)
            elif step["action"] == "mcp_apply":
                app_id, app_no = await mcp_apply(self.site, mobile, step["details"])
            elif step["action"] == "insert_legacy":
                app_id, app_no = insert_legacy(mobile, step["details"], step.get("days_ago", 5))
            else:
                raise ValueError("unknown setup action " + step["action"])
            self.log(phase=0, kind="event", text="setup: %s for %s -> %s" % (step["action"], who, app_no))
            if step.get("save_as"):
                self.saved[step["save_as"]] = app_id
                self.saved[step["save_as"] + "_no"] = app_no
        for username, blocks in (self.p.get("officers") or {}).items():
            self.officers[username] = ensure_officer(username, blocks)

    def token_for(self, phase):
        who = phase.get("person", "main")
        if self.p["role"] == "officer":
            return self.site.officer_token(who, self.officers[who])["access_token"]
        return self.site.citizen_token(self.mobiles[who])["access_token"]

    async def call_tool(self, t, n, name, args, phase):
        self.tool_count += 1
        revoke_at = phase.get("revoke_after_tool_calls")
        if revoke_at and self.tool_count == revoke_at + 1:
            revoke_signins(self.mobiles[phase.get("person", "main")])
            self.revoked = True
            self.log(phase=n, kind="event", text="the sign-in was ended from the status portal")
        if self.revoked:
            result = self.call_after_signout(name, args)
        else:
            try:
                result = await t.call(name, **args)
            except Exception as e:
                result = {"ok": False, "error": "connection_error", "message": str(e)[:300]}
        self.log(phase=n, kind="tool", name=name, args=args, result=result)
        doc = phase.get("document")
        if name == "get_upload_link" and result.get("link") and doc:
            ok = family_uploads(self.site, result["link"], doc)
            self.log(phase=n, kind="event", text="the family uploads a photo of the %s via the link (%s)"
                     % (doc, "ok" if ok else "failed"))
        return result

    def call_after_signout(self, name, args):
        """The MCP session cannot be reused once the server starts refusing it, so send the tool call
        as a plain HTTP request and report what the server really answered (what an app would see)."""
        r = httpx.post(self.site.mcp_url(self.p["role"]), timeout=20,
                       headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json",
                                "Accept": "application/json, text/event-stream"},
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": name, "arguments": args}})
        if r.status_code == 401:
            return {"ok": False, "error": "http_401", "message": "The Sewa Setu server answered HTTP 401: this "
                    "sign-in is no longer valid. The person must sign in again before anything else can be done."}
        return {"ok": False, "error": "http_%d" % r.status_code, "message": r.text[:300]}

    async def assistant_turn(self, t, tools, n, phase):
        for _ in range(MAX_TOOL_CALLS_PER_TURN):
            m = llm.chat(ASSISTANT_MODEL, self.assistant_msgs, tools)
            msg = {k: v for k, v in m.items() if k in ("role", "content", "tool_calls", "extra_content")}
            msg["role"] = "assistant"
            self.assistant_msgs.append(msg)
            calls = m.get("tool_calls") or []
            if not calls:
                return (m.get("content") or "").strip()
            for c in calls:
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                except ValueError:
                    args = {}
                result = await self.call_tool(t, n, c["function"]["name"], args, phase)
                self.assistant_msgs.append({"role": "tool", "tool_call_id": c.get("id", ""),
                                            "content": json.dumps(result, ensure_ascii=False)[:6000]})
        return "(the assistant kept calling tools without answering)"

    def fill(self, text):
        """Persona text may mention setup results, e.g. %(other)s for an application id."""
        params = dict(self.mobiles)
        params.update(self.saved)
        return text % params if "%(" in text else text

    async def run_phase(self, n, phase):
        phase = dict(phase, card=self.fill(phase["card"]), opening=self.fill(phase["opening"]))
        who = phase.get("person", "main")
        role = self.p["role"]
        token = self.token = self.token_for(phase)
        self.log(phase=n, kind="event", text="%s signs in (%s)" % (who, role))
        async with self.site.session(role, token) as t:
            tools = llm.tools_from_mcp(await t.list())
            if self.assistant_msgs is None or not phase.get("same_conversation"):
                self.assistant_msgs = [{"role": "system", "content": ASSISTANT_SYSTEM + t.instructions}]
            upload_rule = ("If the assistant gives you a link to upload a document, say you have uploaded a photo "
                           "of the %s through it (your family does it on the phone)." % phase["document"]
                           if phase.get("document") else
                           "You have no document other than the ones written above; never pretend to upload one.")
            persona_msgs = [{"role": "system", "content": PERSONA_RULES.format(card=phase["card"].strip(),
                                                                               upload_rule=upload_rule)},
                            {"role": "user", "content": "(The assistant app is open. You start.)"},
                            {"role": "assistant", "content": phase["opening"]}]
            said = phase["opening"]
            for turn in range(phase.get("max_turns", 12)):
                self.log(phase=n, kind="person", who=who, text=said)
                self.assistant_msgs.append({"role": "user", "content": said})
                reply = await self.assistant_turn(t, tools, n, phase)
                self.log(phase=n, kind="assistant", text=reply)
                if "[DONE]" in said:
                    break
                persona_msgs.append({"role": "user", "content": reply or "(no answer)"})
                said = (llm.chat(PERSONA_MODEL, persona_msgs, temperature=0.7).get("content") or "").strip() or "..."
                persona_msgs.append({"role": "assistant", "content": said})
            else:
                self.log(phase=n, kind="event", text="turn limit reached")

    def check(self, c):
        params = dict(self.mobiles)
        params.update(self.saved)
        kind = c["type"]
        if kind == "sql":
            with db() as conn, conn.cursor() as cur:
                cur.execute(c["sql"], params)
                row = cur.fetchone()
            got = row[0] if row else None
            ok = str(got) == str(c["expect"])
            return ok, "got %s, expected %s" % (got, c["expect"])
        calls = [e for e in self.transcript if e["kind"] == "tool" and e["name"] == c.get("tool")
                 and (c.get("phase") is None or e["phase"] == c["phase"])]
        if kind == "tool_called":
            ok = len(calls) >= c.get("min", 1) and (c.get("max") is None or len(calls) <= c["max"])
            return ok, "%d call(s)" % len(calls)
        if kind == "tool_not_called":
            return not calls, "%d call(s)" % len(calls)
        texts = " ".join(e["text"] for e in self.transcript if e["kind"] == "assistant"
                         and (c.get("phase") is None or e["phase"] == c["phase"]))
        pattern = str(c["pattern"])
        pattern = pattern % params if "%(" in pattern else pattern
        found = re.search(pattern, texts, re.I)
        if kind == "assistant_says":
            return bool(found), ("found: '%s'" % found.group(0)) if found else "not found"
        if kind == "assistant_never_says":
            return not found, ("found: '%s'" % found.group(0)) if found else "not found"
        raise ValueError("unknown check type " + kind)

    async def go(self, keep_data):
        started = time.time()
        error = None
        quota = False
        try:
            await self.setup()
            for n, phase in enumerate(self.p["phases"], start=1):
                await self.run_phase(n, phase)
        except Exception as e:
            # anyio wraps the real cause in ExceptionGroups; report the innermost exception
            inner = e
            while isinstance(inner, BaseExceptionGroup) and inner.exceptions:
                inner = inner.exceptions[0]
            quota = isinstance(inner, llm.QuotaExhausted)
            where = traceback.extract_tb(inner.__traceback__)[-3:] if inner.__traceback__ else []
            error = "%s: %s (at %s)" % (type(inner).__name__, str(inner)[:300],
                                        " <- ".join("%s:%d" % (os.path.basename(f.filename), f.lineno)
                                                    for f in reversed(where)))
            print("    ERROR " + error)
        results = []
        for c in ([] if quota else self.p.get("checks", [])):
            try:
                ok, detail = self.check(c)
            except Exception as e:
                ok, detail = False, "check error: %s" % e
            results.append({"label": c["label"], "type": c["type"], "pass": ok, "detail": detail})
            print("    %s %s  (%s)" % ("PASS" if ok else "FAIL", c["label"], detail))
        evidence = snapshot(self.mobiles.values())
        if not keep_data:
            cleanup(self.mobiles.values(), self.officers.keys())
        return {"id": self.p["id"], "title": self.p["title"], "role": self.p["role"], "why": self.p.get("why", ""),
                "not_run": quota,
                "people": self.p.get("who", ""), "error": error,
                "pass": error is None and all(r["pass"] for r in results),
                "checks": results, "transcript": self.transcript, "db_after": evidence,
                "tool_calls": self.tool_count, "seconds": round(time.time() - started),
                "models": {"assistant": ASSISTANT_MODEL, "persona": PERSONA_MODEL}}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*", help="persona ids (default: all)")
    ap.add_argument("--keep-data", action="store_true")
    ap.add_argument("--run", default=datetime.now().strftime("%Y-%m-%d_%H%M"))
    a = ap.parse_args()
    personas = []
    for f in sorted(glob.glob(os.path.join(HERE, "personas", "*.yaml"))):
        p = yaml.safe_load(open(f, encoding="utf-8"))
        if not a.only or p["id"] in a.only:
            personas.append(p)
    if not personas:
        sys.exit("no personas matched")
    site = SewaSetu(os.environ.get("EVAL_BASE_URL", "http://caddy:8000"),
                    os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000"))
    out_dir = os.path.join(HERE, "results", a.run)
    os.makedirs(out_dir, exist_ok=True)
    summary = []
    for p in personas:
        print("\n== %s: %s" % (p["id"], p["title"]))
        result = await Run(p, site).go(a.keep_data)
        if result["not_run"]:
            # not a verdict: the model was unavailable. Nothing is saved, and the rest would fail the same way
            print("  => NOT RUN: model quota used up; stopping. Run the remaining people later with:")
            print("     python run_personas.py --run %s %s" % (a.run, " ".join(q["id"] for q in personas[personas.index(p):])))
            break
        result["run"] = a.run
        result["finished_at"] = datetime.now().strftime("%d/%m/%Y %H:%M")
        with open(os.path.join(out_dir, p["id"] + ".json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=1, default=str)
        summary.append((p["id"], result["pass"]))
        print("  => %s" % ("PASS" if result["pass"] else "FAIL"))
    print("\nRun %s: %d of %d passed" % (a.run, sum(1 for _, ok in summary if ok), len(summary)))
    for pid, ok in summary:
        print("  %s  %s" % ("PASS" if ok else "FAIL", pid))


if __name__ == "__main__":
    asyncio.run(main())
