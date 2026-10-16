# Deploying Sewa Setu (portal + two MCP servers + eval dashboard)

One VM, Docker Compose, Caddy in front for HTTPS. Tested on Google Cloud, `e2-medium`, Ubuntu 24.04,
region asia-south1, with HTTP and HTTPS allowed in the firewall and a static external IP.

## 1. The VM (once)

```bash
# in the VM's SSH window
curl -fsSLO https://raw.githubusercontent.com/<owner>/sewasetu-assistant/main/deploy/setup-vm.sh   # or paste the file
bash setup-vm.sh
```

The script installs Docker, adds 2 GB swap and creates a read-only deploy key. Add the printed public
key on GitHub (repository Settings, Deploy keys, write access off), then log out and back in.

## 2. Code and settings

```bash
git clone git@github.com:<owner>/sewasetu-assistant.git
cd sewasetu-assistant
cp .env.example .env
nano .env
```

`.env` on the server (no quotes; generate secrets with `openssl rand -hex 32`):

```ini
PUBLIC_BASE_URL=https://34-93-12-34.sslip.io      # https, your static IP with dashes
SITE_ADDRESS=34-93-12-34.sslip.io                 # same host, no scheme
ADMIN_PASSWORD=<strong password>
SECRET_KEY=<openssl rand -hex 32>
AGENT_SERVICE_KEY=<openssl rand -hex 32>
GEMINI_API_KEY=<only if evals run on this server>
```

`sslip.io` turns the IP into a hostname, so Caddy can get a Let's Encrypt certificate without a
domain. With a real domain, point an A record at the IP and use the domain in both lines.

## 3. Start

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose ps          # db and app become "healthy"; the seed takes a few minutes on first boot
```

On first boot the nightly deemed-approval job runs once and approves every pending application
older than 15 days (a finding we report; behaviour unchanged).

## 4. Officer accounts

Run these yourself; each prints its password once:

```bash
docker compose exec app python scripts/create_officer.py sonari.bo --name "Sonari Block Officer" --blocks Sonari
docker compose exec app python scripts/create_officer.py dhemaji.bo --name "Dhemaji Pathar Block Officer" --blocks "Dhemaji Pathar"
docker compose exec app python scripts/create_officer.py pilot.reviewer --name "Pilot Reviewer" --blocks "Sonari, Dhemaji Pathar"
```

## 5. Check

```bash
B=https://34-93-12-34.sslip.io
curl -s $B/.well-known/oauth-authorization-server | head -c 200; echo
curl -s $B/.well-known/oauth-protected-resource/mcp/citizen; echo
curl -s -o /dev/null -w "agent-api from outside: %{http_code} (must be 404)\n" $B/agent-api/v1/scheme
docker compose --profile eval run --rm -v "$PWD:/repo:ro" evals python smoke_e2e.py --base $B --public $B
# remove the smoke test's data (test mobiles start with 5)
docker compose exec -T db psql -U sewasetu -d sewasetu -f - < eval/cleanup_test_data.sql
```

Endpoints to hand out:

| What | URL |
|---|---|
| Portal | `https://<host>/` |
| Citizen MCP | `https://<host>/mcp/citizen` |
| Officer MCP | `https://<host>/mcp/officer` |
| Eval dashboard | `https://<host>/eval-dashboard/` |

## Updating

```bash
git pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

The database volume is kept. To publish new eval results, commit `eval/results/` and `eval/site/`,
pull on the server (the dashboard is served straight from `eval/site/`).

## Afterwards

When the evaluation window closes: `docker compose down` (keeps data) or delete the VM and its static IP
in the console to stop all charges.
