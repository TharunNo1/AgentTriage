# Standalone Agent Triage dashboard

The browser uses one origin for assets and the opt-in `/v1/console/` API. FastAPI validates Google sign-in
and checks current application access for each request. The legacy session and machine incident APIs remain
available to existing clients. The frontend runtime needs only the internal API address.

## Local Compose

Set `TRIAGE_DASHBOARD_ENABLED=true` in the repository's `.env` and run
`docker compose -f deploy/docker-compose.yml --profile dashboard up --build`. Open
`http://localhost:8080/dashboard`. The port binds to the local interface. The API remains on port 8000.

## Build and deploy the frontend

Run `docker build -t agent-triage-dashboard frontend` from the repository root. Run the image on port 8080 and
set `TRIAGE_API_UPSTREAM` to a trusted internal FastAPI address such as `api:8000`. The frontend runtime must
be able to resolve that address. Set `TRIAGE_DASHBOARD_ENABLED=true` on the API. Terminate HTTPS at your gateway
and route the dashboard origin to the frontend service.

For Kubernetes, set `config.TRIAGE_DASHBOARD_ENABLED=true` on the backend release during initial setup.
Install the frontend as a separate Helm release. The example uses the API Service from the `triage` backend release
in the same namespace.

```bash
helm upgrade --install triage-dashboard deploy/helm/dashboard \
  --set image=registry.example.com/agent-triage-dashboard:VERSION \
  --set apiUpstream=triage-api:8000
```

Route your HTTPS ingress to the `triage-dashboard` service on port 8080. For local Kubernetes verification, use
`kubectl port-forward svc/triage-dashboard 8080:8080` and open `http://localhost:8080/dashboard`.

The frontend's `/healthz` checks its own availability. `/readyz` reports the API's dependency readiness.
## Configure access

Apply `uv run alembic upgrade head` before starting the upgraded API and workers. Configure a Google web client
with the exact redirect URI `<console-origin>/v1/console/auth/callback`. Supply `TRIAGE_CONSOLE_ORIGIN`,
`TRIAGE_CONSOLE_GOOGLE_CLIENT_ID` and `TRIAGE_CONSOLE_GOOGLE_CLIENT_SECRET` to the API using the existing
environment or Kubernetes runtime secret. Use HTTPS in deployment. Google permits HTTP on localhost for development.
Keep OAuth callback query strings out of gateway access logs.

An administrator with database access can register an application and print a private, one-use invitation.

```bash
uv run agent-triage invite-operator --service checkout --application Checkout \
  --email engineer@example.org --role write --configure --hours 24
```

Deliver the code privately. The recipient signs in with the invited Google account and redeems it on the
dashboard or Profile page. Invitations expire after 1–168 hours. Read access covers incident and configuration
views. Read/Write adds decisions, transitions and connectivity checks. Add `--configure` to enable settings edits.
The original service name is the ownership boundary. Revoke legacy human machine-API keys when migrating users.

## Reading the console

Incident numbers are the existing full UUIDs. Your Queue includes active incidents assigned to the signed-in
Google subject and, for reviewers, application incidents awaiting approval. Search filters and incident links can
be bookmarked. Stats show incidents created on each UTC date in the selected range, grouped by their current status.

| Dashboard and stats bucket | Workflow statuses |
|---|---|
| Open | NEW, ESCALATED |
| In Progress | TRIAGING, AWAITING_APPROVAL, REMEDIATING, VERIFYING, MANUAL |
| Closed | RESOLVED, SUPPRESSED |

Health shows the last received alert independently of connectivity. A silence threshold is appropriate for sources
with an expected event cadence. The Jira check reads project metadata and the shared queue check issues Redis PING.
Slack and Resend delivery have no active delivery probe. Mock adapters are labelled. Health and credential presence
describe the API deployment's view of shared adapters. Keep provider selections consistent across API and worker.
Supply the API with read-only Jira project access when checking Jira. Rotate credentials through deployment secrets.

Configuration compares the submitted version under a row lock and records the actor, changed field names and time.
An empty approval window inherits the deployment limit. Application editors can shorten the window. A worker also
applies its deployment limit to previously stored overrides when creating a new proposal. See
[ADR 0022](../docs/adr/0022-application-approval-deadlines.md).
Disabling `TRIAGE_DASHBOARD_ENABLED` closes console endpoints. To roll back, restore the prior API, frontend,
and workers before considering a schema downgrade. Retain migration 0003 to preserve membership and audit history.

## Browser support and verification

Target Baseline Widely available across Chrome, Edge, Firefox and Safari. The console uses native links, forms,
dialogs, Grid, Flexbox and a container query for narrow count cards. Cards retain a usable grid without container
queries. Stats use a keyboard-scrollable data table and load no chart library. Navigation uses document URLs and
the browser history. The interface uses no animated transitions.

Run the real API and browser journeys with Docker and Google Chrome installed. Google consent and external
providers are local test fixtures. The workflow uses its normal dry-run executor.

```bash
uv sync --locked --dev --group browser
uv run --group browser pytest tests/integration/test_console*.py
```
