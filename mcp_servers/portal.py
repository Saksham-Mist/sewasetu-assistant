"""
Client for the portal's internal agent API (/agent-api/v1). Holds no business rules: it passes
the verified sign-in along and returns the portal's answer as-is.
"""

import httpx
from mcp.server.auth.middleware.auth_context import get_access_token

UNAVAILABLE = {"ok": False, "error": "portal_unavailable",
               "message": "the pension portal did not answer; wait a minute and try the same step again"}


class Portal:
    def __init__(self, base_url, service_key):
        self.service_key = service_key
        self.http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=20)

    def _headers(self, claims):
        return {
            "X-Service-Key": self.service_key,
            "X-Subject": claims.get("sub", ""),
            "X-Role": claims.get("role", ""),
            "X-Client-Id": claims.get("client_id", ""),
            "X-Token-Kind": claims.get("kind", "access"),
            "X-Token-Jti": claims.get("jti", ""),
            "X-Audience": claims.get("aud", ""),
        }

    async def session_live(self, claims):
        try:
            r = await self.http.get("/agent-api/v1/session/" + claims.get("role", ""),
                                    headers=self._headers(claims))
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def call(self, method, path, json=None, params=None):
        """Call the agent API as the signed-in person of the current MCP request."""
        token = get_access_token()
        claims = (token.claims or {}) if token else {}
        try:
            r = await self.http.request(method, "/agent-api/v1" + path, json=json, params=params,
                                        headers=self._headers(claims))
            return r.json()
        except (httpx.HTTPError, ValueError):
            return dict(UNAVAILABLE)
