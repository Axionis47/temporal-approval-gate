# Async Temporal Approval Gate

A purchasing team uses this gate to require an authorized human decision before a high-value purchase order is recorded. The workflow waits for a Slack button click, resumes when a worker returns, and keeps approval, rejection, and expiry separate. The sample order is USD 50,000.00.

## Why it matters now

Purchasing and automation teams need to handle decisions that can outlive a process or deployment, while preserving who authorized an action. Kernel reported in September 2026 that thousands of its managed authentication workflows had paused for people or external approvals before resuming. This demo applies the same durable wait to purchasing. Its visible outcome is one ledger row after the worker is killed and two copies of the approval arrive. [Kernel's account of human approval workflows](https://temporal.io/blog/authentication-is-a-long-running-workflow)

## Run the local demo

Use Python 3.11 or later and the [Temporal CLI](https://docs.temporal.io/cli). From this directory, install the project dependencies.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
mkdir -p .data
temporal server start-dev --ip 127.0.0.1 --db-filename .data/temporal.sqlite
```

Run the verification in a second terminal from the same directory.

```sh
source .venv/bin/activate
python verify.py
```

The verifier reads [the example order](fixtures/order.json), starts its own webhook and worker, sends signed Slack-shaped requests, and uses a temporary SQLite ledger. Expect these results.

```text
PASS: invalid callbacks rejected. Mismatched actor, workspace, and request cannot commit.
PASS: replay committed one USD 50,000.00 order after a worker crash and duplicate approval.
PASS: rejection and deadline expiry both leave the ledger unchanged
```

## Follow an approval

1. [The CLI](approval_gate/bootstrap.py) loads the order and generates a per-request correlation nonce. [The Temporal client adapter](approval_gate/adapters/outbound/temporal_client.py) starts one workflow ID per order.
2. [The workflow](approval_gate/adapters/outbound/temporal_workflow.py) publishes the request through an activity and waits with a durable timer. The notice is stored locally in fixture mode. The Slack adapter sends a message with Approve and Reject buttons when configured.
3. [The HTTP adapter](approval_gate/adapters/inbound/slack_callback.py) verifies Slack's HMAC and five-minute timestamp window before parsing the form. It queues a Temporal Signal. Acknowledgment means receipt, and the workflow determines whether the decision qualifies. [Slack request signing](https://docs.slack.dev/authentication/verifying-requests-from-slack), [Temporal message passing](https://docs.temporal.io/encyclopedia/workflow-message-passing)
4. [The approval rules](approval_gate/domain/approval.py) bind the decision to its workspace, request nonce, and authorized actor. The workflow accepts the first valid decision before the deadline. Rejection and expiry complete without a write.
5. [The commit activity](approval_gate/adapters/outbound/activities.py) writes through [the SQLite ledger](approval_gate/adapters/outbound/sqlite_ledger.py). The order ID is the idempotency key. The ledger returns success for the same approved order and raises a conflict if a retry presents different terms.

The HTTP adapter uses a Signal so it can acknowledge when the Temporal Service has recorded the click, even if no worker is polling. The worker decides after resuming. Slack posting uses activity retries and can deliver more than one notice. Each copy shares the same request nonce, and only the first qualifying decision can commit. [Slack acknowledgment deadline](https://docs.slack.dev/interactivity/handling-user-interaction/), [Temporal durable execution](https://docs.temporal.io/durable-execution)

## Run through a Slack test workspace

Create a copy of the order fixture with a unique `order_id`, the test workspace's `workspace_id`, and the designated approvers' Slack user IDs. Treat the submitting CLI and the approver list as operator-controlled configuration. Install a Slack app with the `chat:write` bot scope in the test channel and enable Interactivity. Set its request URL to the HTTPS endpoint forwarding to `POST /slack/actions`. [Slack button interactions](https://docs.slack.dev/reference/block-kit/block-elements/button-element/), [Slack message API](https://docs.slack.dev/reference/methods/chat.postMessage/)

Supply `SLACK_BOT_TOKEN`, `SLACK_CHANNEL`, and `SLACK_SIGNING_SECRET` to the relevant processes through environment variables. Run these commands in separate terminals while Temporal is running.

```sh
python -m approval_gate.bootstrap worker
python -m approval_gate.bootstrap webhook
python -m approval_gate.bootstrap request path/to/test-order.json
python -m approval_gate.bootstrap status PO-1042
```

Replace `PO-1042` in the status command with the ID you submitted. The default ledger is `.data/approvals.sqlite`. Set `APPROVAL_LEDGER`, `TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE`, or `APPROVAL_TASK_QUEUE` if you need a different local configuration.

## Engineering decisions

Keep approval decisions in Temporal history and put external writes in activities. When a worker restarts, Temporal replays the workflow. The ledger uses the order ID to identify a repeat commit. The verifier stops the worker and submits the same approval twice.

## Adjacent use cases

A support team could approve a large refund. Reuse the durable wait and duplicate handling. Add refund limits, approver rules, and a payment adapter.

## Verification boundary

The local checks ran with Temporal CLI 1.10.0, Temporal Python SDK 1.37.0, and SQLite. They covered a hard worker restart, real Temporal Signals and history replay, signed HTTP fixture callbacks, a repeat ledger commit, rejection, and expiry. Live Slack button delivery requires an installed test app and reachable HTTPS endpoint. The demo simulates the final order write in SQLite. A production ERP adapter needs to enforce the same order-level idempotency key.

## Project record

The local implementation was first verified on November 25, 2026. The initial commit uses June 26, 2026 as a retrospective portfolio date.
