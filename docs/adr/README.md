# Architecture Decision Records

See [0001](0001-record-architecture-decisions.md) for why and how we record decisions. New ADRs use [template.md](template.md).

| # | Title | Status |
|---|-------|--------|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-trunk-based-development.md) | Trunk-based development and branch naming | Accepted |
| [0003](0003-ingest-api.md) | Webhook ingest API | Accepted |
| [0004](0004-postgres-system-of-record.md) | PostgreSQL as system of record | Accepted |
| [0005](0005-redis-arq-job-queue.md) | Redis + arq for background jobs | Accepted |
| [0006](0006-incident-state-machine.md) | Incident lifecycle state machine | Accepted |
| [0007](0007-agent-layer.md) | Agent layer: model-agnostic interface, Gemini default | Accepted |
| [0008](0008-remediation-safety-policy.md) | Remediation safety policy | Accepted |
| [0009](0009-observability.md) | Observability | Accepted |
| [0010](0010-packaging-and-deployment.md) | Packaging and deployment | Accepted |
| [0011](0011-dashboard.md) | Operator dashboard | Accepted |
| [0012](0012-gemini-analysis-rollout.md) | Roll out Gemini incident analysis in the worker | Proposed |
| [0013](0013-slack-webhook-notifications.md) | Send operator notifications through Slack incoming webhooks | Proposed |
| [0014](0014-resend-email-notifications.md) | Deliver incident notifications through the Resend email API | Proposed |
| [0015](0015-jira-cloud-ticketing.md) | Synchronize incident tickets to Jira Cloud | Proposed |
| [0017](0017-dashboard-rbac.md) | Dashboard and incident role-based access | Proposed |
| [0018](0018-standalone-dashboard.md) | Deploy the dashboard independently of FastAPI | Proposed |
| [0019](0019-team-scoped-workflow-engine.md) | A versioned workflow engine for team-owned records | Proposed |
| [0020](0020-approved-dry-run-delivery.md) | Recover delivery of approved dry-run work | Proposed |
| [0021](0021-application-operator-console.md) | Application-scoped access to the operator console | Proposed |
| [0022](0022-application-approval-deadlines.md) | Bound application approval windows by the deployment deadline | Proposed |
| [0023](0023-workflow-simulator.md) | Exercise the incident workflow with signed synthetic alerts | Proposed |
