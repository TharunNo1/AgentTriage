# 0022. Bound application approval windows by the deployment deadline

- Status: Proposed
- Date: 2026-11-29
- Deciders: Pending review

## Context

ADR 0021 lets an application editor set a window for new approvals. An override could extend the time available to approve an action beyond the deployment operator's configured deadline.

## Decision

The deployment approval TTL defines the maximum window for newly created proposals. A configuration editor can shorten that window or inherit it. The API validates writes after checking the editor's permission. When creating an approval, the worker uses the shorter of the stored override and its deployment TTL. It uses that duration for both the persisted deadline and expiry job. The settings view reports the effective duration.

## Alternatives considered

Validating only on save would miss existing overrides after a deployment operator tightens the TTL. Rewriting existing pending approvals would change a deadline already shown to a reviewer and require rescheduling outstanding jobs.

## Consequences

Existing settings remain readable. Pending approvals keep their recorded expiry, and expired or replaced proposals still fail the existing locked decision check. Deploy workers before enabling this rule in the UI and keep API and worker TTL settings aligned. Rolling the worker back restores the older interpretation for future proposals.

