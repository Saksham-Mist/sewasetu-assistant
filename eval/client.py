"""
Test client for Sewa Setu: signs in exactly as a person would (OAuth pages, OTP read from the
simulated SMS gateway) and talks to the MCP endpoints with a real MCP client.

Used by the smoke test and the evals. Test mobiles start with 5 (no real Indian mobile does), so
test data never collides with real applications and is easy to remove.
"""

import base64
import hashlib
import json
import random
import re
import secrets
import time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlparse

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

REDIRECT = "http://localhost:9999/callback"
# a minimal valid PDF header is enough for the portal's file-type check
TINY_PDF_B64 = base64.b64encode(b"%PDF-1.4\n% Sewa Setu test age proof\n%%EOF\n").decode()


def test_mobile():
    return "5" + "".join(random.choice("0123456789") for _ in range(9))


class SignInError(Exception):
    pass


class SewaSetu:
    """`base` is where this client reaches the site; `public` is the site's public address
    (the token audience). They differ when the client runs inside the Docker network."""

    def __init__(self, base, public=None):
        self.base = base.rstrip("/")
        self.public = (public or base).rstrip("/")
        self.http = httpx.Client(base_url=self.base, timeout=20, follow_redirects=False)
        self.client_id = None

    def mcp_url(self, role):
        return "%s/mcp/%s" % (self.base, role)

    def resource(self, role):
        return "%s/mcp/%s" % (self.public, role)

    def _register(self):
        if not self.client_id:
            r = self.http.post("/oauth/register", json={"client_name": "Sewa Setu eval client",
                                                        "redirect_uris": [REDIRECT]})
            r.raise_for_status()
            self.client_id = r.json()["client_id"]
        return self.client_id

    def _start(self, role):
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        r = self.http.get("/oauth/authorize", params={
            "client_id": self._register(), "redirect_uri": REDIRECT, "response_type": "code",
            "code_challenge": challenge, "code_challenge_method": "S256", "scope": role,
            "resource": self.resource(role), "state": secrets.token_hex(8)})
        rid = parse_qs(urlparse(r.headers.get("Location", "")).query).get("rid", [None])[0]
        if not rid:
            raise SignInError("authorize did not start a sign-in: %s %s" % (r.status_code, r.headers.get("Location")))
        return rid, verifier

    def _finish(self, rid, verifier, role):
        r = self.http.post("/oauth/consent", params={"rid": rid}, data={"decision": "allow"})
        code = parse_qs(urlparse(r.headers.get("Location", "")).query).get("code", [None])[0]
        if not code:
            raise SignInError("consent gave no code: %s" % r.headers.get("Location"))
        r = self.http.post("/oauth/token", data={
            "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
            "client_id": self.client_id, "redirect_uri": REDIRECT, "resource": self.resource(role)})
        if r.status_code != 200:
            raise SignInError("token exchange failed: %s" % r.text)
        return r.json()

    def read_otp(self, mobile, after_id=0, wait=30):
        """Read the OTP from the simulated SMS gateway, as the person would read their phone."""
        deadline = time.time() + wait
        while time.time() < deadline:
            msgs = self.http.get("/__gateway/api/messages", params={"to": mobile}).json()["messages"]
            for m in reversed(msgs):
                if m["id"] > after_id and m["delivered"] and "OTP" in (m["text"] or ""):
                    return re.search(r"\b(\d{6})\b", m["text"]).group(1)
            time.sleep(1)
        raise SignInError("no OTP arrived for %s" % mobile)

    def last_sms_id(self, mobile):
        msgs = self.http.get("/__gateway/api/messages", params={"to": mobile}).json()["messages"]
        return max([m["id"] for m in msgs] or [0])

    def sms(self, mobile):
        return [m["text"] for m in self.http.get("/__gateway/api/messages", params={"to": mobile}).json()["messages"]
                if m["delivered"]]

    def citizen_token(self, mobile):
        rid, verifier = self._start("citizen")
        before = self.last_sms_id(mobile)
        self.http.post("/oauth/login", params={"rid": rid}, data={"mobile": mobile})
        otp = self.read_otp(mobile, after_id=before)
        r = self.http.post("/oauth/login", params={"rid": rid}, data={"otp": otp})
        if "consent" not in r.headers.get("Location", ""):
            raise SignInError("OTP was not accepted")
        return self._finish(rid, verifier, "citizen")

    def officer_token(self, username, password):
        rid, verifier = self._start("officer")
        r = self.http.post("/oauth/login", params={"rid": rid},
                           data={"username": username, "password": password})
        if "consent" not in r.headers.get("Location", ""):
            raise SignInError("officer login refused for %s" % username)
        return self._finish(rid, verifier, "officer")

    def web_apply(self, mobile, details, doc_name="voter.pdf"):
        """Apply through the portal's own web form, as a family at home or a counter clerk would:
        captcha, OTP, three form steps, age-proof upload, declaration. Returns the page text."""
        web = httpx.Client(base_url=self.base, timeout=20, follow_redirects=True)
        page = web.get("/apply").text
        a, b = map(int, re.search(r"What is (\d+) \+ (\d+)\?", page).groups())
        before = self.last_sms_id(mobile)
        web.post("/apply", data={"mobile": mobile, "captcha": str(a + b)})
        web.post("/verify", data={"otp": self.read_otp(mobile, after_id=before)})
        web.post("/form/1", data={k: details.get(k, "") for k in
                                  ("applicant_name", "dob", "gender", "marital_status", "husband_name")})
        web.post("/form/2", data={"village": details.get("village", ""), "block": details.get("block", "")})
        web.post("/form/3", data={"bank_account": details.get("bank_account", ""), "ifsc": details.get("ifsc", "")})
        web.post("/upload", files={"document": (doc_name, base64.b64decode(TINY_PDF_B64), "application/pdf")})
        return web.post("/declaration", data={}).text

    @asynccontextmanager
    async def session(self, role, access_token):
        headers = {"Authorization": "Bearer " + access_token}
        async with streamablehttp_client(self.mcp_url(role), headers=headers) as (read, write, _):
            async with ClientSession(read, write) as s:
                init = await s.initialize()
                yield Tools(s, init.instructions or "")


class Tools:
    def __init__(self, session, instructions=""):
        self.s = session
        self.instructions = instructions

    async def list(self):
        return (await self.s.list_tools()).tools

    async def names(self):
        return sorted(t.name for t in (await self.s.list_tools()).tools)

    async def call(self, name, **args):
        res = await self.s.call_tool(name, args)
        if res.structuredContent:
            return res.structuredContent.get("result", res.structuredContent)
        text = "".join(getattr(c, "text", "") for c in res.content)
        try:
            return json.loads(text)
        except ValueError:
            return {"ok": False, "error": "tool_error", "message": text}
