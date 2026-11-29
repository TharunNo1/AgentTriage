# 0021. Application-scoped access to the operator console

- Status: Proposed
- Date: 2026-11-29
- Deciders: Pending review

## Context

The incident dashboard has platform-wide bearer roles. A browser operator needs a separate identity and different permissions across services. Incidents already carry a service and the fingerprint normalizes its spelling. Production integrations are currently configured per deployment.

## Decision

Continue the independently deployed HTML/CSS/JavaScript frontend described in ADR 0018. This decision proposes superseding the Phase 4 frontend stack in ADR 0011 and the browser bearer credential in ADR 0017. The existing machine API retains its authentication contract.

An application owns one canonical service identifier. Administrators register lowercase identifiers through the invitation CLI. PostgreSQL joins incidents to the registered service using its normalized name, including incidents created before migration. This model requires trusted ingestion clients and unique service names within the deployment. Organizations reusing service names across trust boundaries require separate deployments or a scoped ingestion and fingerprint migration.

Use Google's web-server authorization code flow with PKCE, a one-time Redis state bound to a host-only cookie, and the verified identity from Google's authenticated UserInfo endpoint. Use the Google subject as the durable identity. Redis stores expiring opaque session lookups. The browser receives a Secure, HttpOnly, SameSite=Lax cookie. Same-origin script requests include a custom header for mutations. Keep cross-origin credentialed access disabled.

An administrator issues an expiring random code bound to a verified email and application. Redemption consumes its stored digest and grants membership in one transaction. Read/Write allows incident transitions, approval decisions and health checks. Configuration editing requires an additional grant. Personal profile edits, invitation redemption and self-removal are available to the account owner. Each application API reads current membership. Incident commands lock and verify membership and incident ownership inside the workflow transaction.

Store versioned, non-secret settings and field-level change history per application. The approval window affects future proposals only. The alert silence threshold governs an observational health warning. Keep deployment credentials in the existing environment/secret manager. Read-only integration checks run against configured destinations with fixed operations, timeouts and sanitized summaries. Keep the last completed snapshot in PostgreSQL.

## Alternatives considered

A browser service filter over the global API would disclose data to other application members. Duplicating the workflow for browser actions would create a second decision path. Introducing a general team workflow engine now would expand the data migration beyond the incident console.

## Consequences

Apply migration 0003 before upgrading workers or enabling the console. Register each application explicitly. Revoke previous human bearer keys before relying on scoped access. Follow the deployment guide for Google configuration and rollback. Health represents the adapter configuration visible to the API process. Deploy the same provider selections to API and worker, using least-privilege credentials. Browser verification uses an optional Playwright development group.

See the [operator console guide](../../frontend/README.md) and [Google web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server).

