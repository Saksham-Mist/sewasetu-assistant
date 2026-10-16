# Sewa Setu assistant

Any AI assistant (Claude, ChatGPT, or any app that speaks MCP) can now help a citizen apply for
Purvanchal's Old Age Pension and follow it up, and a block officer's assistant can work through her
queue and record decisions against her own name. The Sewa Setu portal stays the system of record:
an application made through an assistant is the same record the counter and the department see.

**Live:** https://34-133-208-57.sslip.io

| What | Address |
|---|---|
| Portal (web form, status, department login) | https://34-133-208-57.sslip.io/ |
| Citizen MCP endpoint | https://34-133-208-57.sslip.io/mcp/citizen |
| Officer MCP endpoint | https://34-133-208-57.sslip.io/mcp/officer |
| Eval dashboard | https://34-133-208-57.sslip.io/eval-dashboard/ |
| Simulated SMS inbox (read OTPs here) | https://34-133-208-57.sslip.io/__gateway/ |

The assistant channel is a pilot for **Sonari** and **Dhemaji Pathar** blocks; other blocks apply on
the web form or at the counter as before.

## How it fits together

```
 AI assistant (MCP client)
     |  signs the person in on the portal's own OAuth pages (OTP for citizens,
     |  departmental login for officers); the token is bound to one endpoint
     v
 Caddy (HTTPS, one public origin)
     |-- /mcp/citizen  -> citizen MCP server  (10 tools)  --+
     |-- /mcp/officer  -> officer MCP server  (4 tools)   --+-- internal agent API (/agent-api/v1,
     |-- /eval-dashboard/ -> static eval results            |   not reachable from the internet)
     '-- everything else  -> Sewa Setu portal (Flask)  <----+   uses the portal's own validators
                                     |
                                  Postgres (the system of record)
```

- **No business rules in the MCP servers.** Every application goes through the portal's
  `validate_application()` and `create_application()`, exactly like the web form.
- **Two endpoints, two audiences.** A citizen's token does not work at the officer endpoint, and the
  citizen's assistant cannot see officer tools. The mobile number always comes from the sign-in.
- **The person confirms, the code enforces.** Read-back with a confirmation code tied to the exact
  details (including the full bank account number and its digit count), explicit declaration,
  officers' reasons recorded against their name, sign-ins that end immediately when ended.

The reasoning is in the [design note](docs/design-note.md); every change to the portal is listed in
[CHANGES.md](CHANGES.md).

## Try it with Claude Code

```bash
claude mcp add --transport http sewasetu-citizen https://34-133-208-57.sslip.io/mcp/citizen
claude mcp add --transport http sewasetu-officer https://34-133-208-57.sslip.io/mcp/officer
claude
```

In Claude Code run `/mcp`, pick a server and choose **Authenticate**. Citizens sign in with a mobile
number and the OTP from the SMS inbox above; officers with a departmental login. Then, for example:
*"My grandmother Sewali Gogoi, 70, from Kathoni village in Dhemaji Pathar, wants to apply for the old
age pension."*

## Run it locally

```bash
cp .env.example .env     # fill in ADMIN_PASSWORD, SECRET_KEY, AGENT_SERVICE_KEY (long random strings)
docker compose up -d --build
```

Everything is then on http://localhost:8000 (MCP endpoints at `/mcp/citizen` and `/mcp/officer`).
The first start loads about 100,000 seed applications. Officer accounts:

```bash
docker compose exec app python scripts/create_officer.py sonari.bo --name "Sonari Block Officer" --blocks Sonari
```

Server deployment (HTTPS, one VM): [docs/DEPLOY.md](docs/DEPLOY.md).

## Evals

Fifteen invented people, eleven citizens and four block officers, each with a reason for existing
and checks on the portal's database afterwards. A model plays each person, another plays the
assistant through the real MCP endpoints, and SQL decides pass or fail. Key people were also played
by hand in real Claude Code on a small model. Results, conversations and what we changed because of
them: [eval dashboard](https://34-133-208-57.sslip.io/eval-dashboard/) and
[eval/changelog.md](eval/changelog.md).

```bash
# scripted end-to-end check (no model): citizen applies, officer decides, sign-out, duplicates
docker compose --profile eval run --rm -v "$PWD:/repo:ro" evals python smoke_e2e.py
# all invented people (needs GEMINI_API_KEY in .env), then rebuild the dashboard
docker compose --profile eval run --rm evals python run_personas.py
docker compose --profile eval run --rm evals python build_dashboard.py
```

## Layout

```
app/            the Sewa Setu portal (Flask): web form, status portal, admin, OAuth server
  agent_api.py  internal API behind the MCP servers (uses the portal's own rules)
  scripts/      nightly deemed-approval job, officer account management
mcp_servers/    the two MCP servers (one code base, MCP_ROLE=citizen|officer)
eval/           test client, smoke test, persona evals, dashboard builder, results
docs/           design note, deployment guide, the portal's original documentation
Caddyfile       HTTPS front door and routing
seed/, smsgw/   the department's data snapshot and the simulated SMS gateway
```
