# Approval workflow and dry-run recovery

Agent Triage records operator approvals and recovers missed queue jobs for approved dry-run actions. This guide covers the behavior delivered in PR #21.

## How recovery works

1. An authorized operator reviews a pending proposal and submits a decision through `POST /v1/incidents/{id}/approval`. An expired approval returns HTTP 409 even if its expiry job has yet to run. Supply `approval_id` to tie the decision to the proposal you reviewed.
2. Approval records a dispatch deadline on the action in the same PostgreSQL transaction as the decision and timeline event. The API then tries to enqueue execution in Redis.
3. Workers check for due actions at startup and every minute. Stable job IDs let workers retry delivery after a missed enqueue. If a worker finds that remediation mode has changed from `dry_run`, it cancels the enrolled action and escalates the incident.
4. A successful dry run records the verification deadline. Verification looks for firing signals after the execution event in incident timeline order, then clears the deadline and resolves or escalates the incident.

Recovery applies to approved dry-run actions. Delivery is at least once, so a dry-run attempt can repeat while the committed action status guards the timeline transition.

## Rollout and rollback

Apply Alembic migration `0002`, upgrade the workers, then deploy the API. Existing actions start with an empty dispatch deadline. To roll back, restore the previous API to stop enrolling new actions, drain outstanding work with the upgraded workers, and confirm that no dispatch deadlines remain before reverting the migration.

## Validate locally

Run from the repository root with Docker running. The integration tests use disposable PostgreSQL and Redis containers and test adapters for external integrations.

```bash
uv sync --all-extras --dev --locked
uv run pytest tests/integration/test_workflow.py tests/unit/test_auth.py
```

The tests cover expired approvals, decisions for stale proposals, missed execution and verification jobs, and verification against the incident timeline.

See [ADR 0020](../adr/0020-approved-dry-run-delivery.md) for the delivery decision and [ADR 0019](../adr/0019-team-scoped-workflow-engine.md) for the proposed workflow engine.
