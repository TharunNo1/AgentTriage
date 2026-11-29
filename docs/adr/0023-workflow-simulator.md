# 0023. Exercise the incident workflow with signed synthetic alerts

- Status: Proposed
- Date: 2026-11-29
- Deciders: Pending review

## Context

Operators need reproducible incidents without a fleet. Direct database fixtures would skip ingestion authentication, deduplication, the worker and approval expiry. Message normalization removes UUIDs and numbers from alert messages.

## Decision

Add an opt-in simulator to isolated local and demo deployments using mock analysis, mock ticketing and dry-run remediation. Register simulated services in the regular application and membership tables. Mark applications and incidents persistently. Only explicitly authorized human operators or dedicated simulator CLI clients can provision simulated services. Application permissions still govern access, assignment and approvals.

Persist a scenario and run UUID before delivery. Generate bounded generic webhook payloads from a fixed catalog. Include the UUID in the title, which the fingerprint preserves, and use stable delivery slots within each run. Sign each delivery using the existing webhook HMAC protocol. Correlate the delivery receipt and incident atomically at ingestion. Recurrence requires an actual dry-run execution and a still-open verification window. A resolved signal follows ordinary recovery semantics.

Capture simulated notifications locally with their severity and application-scoped incident link. Keep queued synthetic work isolated if a worker restarts under different settings. Record claim and transfer as assignment events in the incident transaction without changing workflow state or approval authorization.

## Alternatives considered

A second incident engine would make regressions in the real workflow invisible. Sending fabricated notifications directly from the simulator would hide failures between escalation and delivery.

## Consequences

An additive migration records simulation provenance. Existing incidents remain operational. Producers use a reserved simulator service namespace. Shared deployment secrets, external notifications and live execution are unnecessary for demos. Scenario expectations follow the mock rules and must be reviewed when those rules change.

