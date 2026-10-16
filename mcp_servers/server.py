"""
Sewa Setu MCP server. One program, two deployments: MCP_ROLE=citizen or MCP_ROLE=officer.

Each deployment only registers its own role's tools, so a citizen's assistant cannot see officer
tools at all. Streamable HTTP, stateless, JSON responses.
"""

import os
import logging
from urllib.parse import urlparse

from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse

import citizen
import officer
from auth import PortalTokenVerifier
from portal import Portal

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

ROLE = os.environ.get("MCP_ROLE", "")
if ROLE not in ("citizen", "officer"):
    raise SystemExit("MCP_ROLE must be citizen or officer")
PUBLIC_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
RESOURCE_URL = (os.environ.get(ROLE.upper() + "_MCP_URL") or PUBLIC_URL + "/mcp/" + ROLE).rstrip("/")
SERVICE_KEY = os.environ.get("AGENT_SERVICE_KEY", "")
if not SERVICE_KEY:
    raise SystemExit("AGENT_SERVICE_KEY is required")

module = citizen if ROLE == "citizen" else officer
portal = Portal(os.environ.get("PORTAL_INTERNAL_URL", "http://app:8000"), SERVICE_KEY)

mcp = FastMCP(
    name="Sewa Setu " + ("Old Age Pension (citizen)" if ROLE == "citizen" else "block officer"),
    instructions=module.INSTRUCTIONS,
    host="0.0.0.0",
    port=int(os.environ.get("PORT", "8080")),
    streamable_http_path=urlparse(RESOURCE_URL).path,
    stateless_http=True,
    json_response=True,
    token_verifier=PortalTokenVerifier(ROLE, RESOURCE_URL, PUBLIC_URL, portal),
    auth=AuthSettings(
        issuer_url=PUBLIC_URL,
        resource_server_url=RESOURCE_URL,
        required_scopes=[ROLE],
        validate_token_resource=True,
        service_documentation_url=PUBLIC_URL + "/about",
    ),
)
module.register(mcp, portal, PUBLIC_URL)


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(request):
    return JSONResponse({"ok": True, "role": ROLE})


if __name__ == "__main__":
    logging.getLogger("sewasetu").info("serving %s tools at %s", ROLE, RESOURCE_URL)
    mcp.run(transport="streamable-http")
