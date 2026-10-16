"""
Sign-in check for the MCP servers.

Tokens are RS256 JWTs issued by the Sewa Setu portal. A token is accepted only if:
  * its signature verifies against the portal's published keys (JWKS);
  * `iss` is the portal and `aud` is THIS endpoint (a citizen token is useless at the officer
    endpoint and vice versa);
  * `scope`, `role` and `sub` all say the role this server serves;
  * it has not expired, and the portal confirms the sign-in is still live (not signed out,
    not ended from the status portal). A dead sign-in gives HTTP 401, which makes the
    assistant ask the person to sign in again.
"""

import logging

import httpx
import jwt
from mcp.server.auth.provider import AccessToken

log = logging.getLogger("sewasetu.mcp.auth")


class PortalTokenVerifier:
    def __init__(self, role, resource_url, issuer, portal):
        self.role = role
        self.audiences = [resource_url.rstrip("/"), resource_url.rstrip("/") + "/"]
        self.issuer = issuer.rstrip("/")
        self.portal = portal
        self._keys = {}

    async def _key(self, kid):
        if kid not in self._keys:            # first use, or the portal rotated its key
            try:
                r = await self.portal.http.get("/.well-known/jwks.json")
                self._keys = {k["kid"]: jwt.PyJWK(k).key for k in r.json().get("keys", [])}
            except (httpx.HTTPError, ValueError, KeyError, jwt.PyJWTError) as e:
                log.warning("could not fetch portal keys: %s", e)
        return self._keys.get(kid)

    async def verify_token(self, token):
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError:
            return None
        key = await self._key(kid)
        if key is None:
            return None
        try:
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.audiences,
                                issuer=self.issuer, options={"require": ["exp", "iss", "aud", "sub"]})
        except jwt.PyJWTError:
            return None
        if (claims.get("scope") != self.role or claims.get("role") != self.role
                or not str(claims.get("sub", "")).startswith(self.role + ":")):
            return None
        if not await self.portal.session_live(claims):
            return None
        return AccessToken(token=token, client_id=claims.get("client_id", ""), scopes=[self.role],
                           expires_at=claims["exp"], resource=claims["aud"], subject=claims["sub"],
                           claims=claims)
