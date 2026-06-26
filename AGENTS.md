# Async Temporal Approval Gate

Build a Temporal workflow that waits for an authorized Slack approval before committing a high-value purchase order.

- Keep workflow code deterministic. Perform Slack calls and purchase-order writes in activities, with a stable idempotency key for the write.
- Verify Slack signatures and timestamps. Bind each decision to an authorized approver and the correct workflow. Model approval, rejection, and timeout as distinct outcomes.
- Demonstrate submitting a simulated $50,000 order, restarting the worker while the workflow is pending, approving in Slack, and observing one write after replay. Verify rejection and duplicate callbacks.

## Required architecture

Use hexagonal architecture (ports and adapters). Keep policy in the domain and coordinate use cases in the application. Keep external I/O in adapters. Dependencies point toward the domain.

Keep the purchase order approval rules and state transitions deterministic in the core. Use Temporal for orchestration and Slack interactions for inbound decisions. Put external calls and idempotent purchase-order writes in activities.

## Test data

Seed a fictional $50,000 purchase order and designated approvers. Generate Slack `block_actions` fixtures for approval, rejection, unauthorized actors, duplicate callbacks, and stale signed requests. Use a Slack test workspace for the real button interaction. [Slack block actions payload](https://docs.slack.dev/reference/interaction-payloads/block_actions-payload/)

## Repository demos

Use synthetic fixtures. Keep credentials and customer data out of version control. Record which checks ran and which integrations require a live environment.
