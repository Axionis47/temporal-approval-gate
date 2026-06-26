import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import timedelta
import json
import os
from pathlib import Path
from secrets import token_urlsafe

from temporalio.client import Client
from temporalio.worker import Worker
import uvicorn

from approval_gate.adapters.inbound.slack_callback import create_app
from approval_gate.adapters.outbound.activities import ApprovalActivities
from approval_gate.adapters.outbound.slack_notifier import SlackNotices
from approval_gate.adapters.outbound.sqlite_ledger import SqliteApprovalLedger
from approval_gate.adapters.outbound.temporal_client import TemporalApprovals
from approval_gate.adapters.outbound.temporal_workflow import PurchaseOrderApproval
from approval_gate.domain.approval import ApprovalRequest, PurchaseOrder


async def run_worker(client: Client, queue: str) -> None:
    ledger = SqliteApprovalLedger(Path(os.getenv("APPROVAL_LEDGER", ".data/approvals.sqlite")))
    bot_token, channel = os.getenv("SLACK_BOT_TOKEN"), os.getenv("SLACK_CHANNEL")
    if bool(bot_token) != bool(channel):
        raise ValueError("configure SLACK_BOT_TOKEN and SLACK_CHANNEL together")
    notices = SlackNotices(bot_token, channel) if bot_token and channel else ledger
    activities = ApprovalActivities(notices, ledger)
    with ThreadPoolExecutor(max_workers=4) as executor:
        worker = Worker(
            client,
            task_queue=queue,
            workflows=[PurchaseOrderApproval],
            activities=[activities.post_approval_request, activities.commit_purchase_order],
            activity_executor=executor,
            sticky_queue_schedule_to_start_timeout=timedelta(seconds=2),
        )
        await worker.run()


def load_request(path: Path) -> ApprovalRequest:
    fields = json.loads(path.read_text())
    order = PurchaseOrder(
        fields["order_id"], fields["supplier"], fields["amount_cents"], fields["currency"]
    )
    return ApprovalRequest(
        order, fields["workspace_id"], tuple(fields["approver_ids"]),
        fields["approval_seconds"], token_urlsafe(24),
    )


async def run(args: argparse.Namespace) -> None:
    client = await Client.connect(
        os.getenv("TEMPORAL_ADDRESS", "127.0.0.1:7233"),
        namespace=os.getenv("TEMPORAL_NAMESPACE", "default"),
    )
    queue = os.getenv("APPROVAL_TASK_QUEUE", "purchase-order-approval")
    workflows = TemporalApprovals(client, queue)
    if args.command == "worker":
        await run_worker(client, queue)
    elif args.command == "webhook":
        secret = os.getenv("SLACK_SIGNING_SECRET")
        if not secret:
            raise ValueError("set SLACK_SIGNING_SECRET before starting the Slack webhook")
        app = create_app(workflows, secret)
        await uvicorn.Server(
            uvicorn.Config(app, host=args.host, port=args.port, access_log=False)
        ).serve()
    elif args.command == "request":
        workflow_id = await workflows.start(load_request(args.file))
        print(json.dumps({"workflow_id": workflow_id}))
    else:
        status = await workflows.status(f"purchase-order:{args.order_id}")
        print(json.dumps(asdict(status)))


def main() -> None:
    parser = argparse.ArgumentParser(description="Submit and approve high-value purchase orders.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("worker")
    webhook = commands.add_parser("webhook")
    webhook.add_argument("--host", default="127.0.0.1")
    webhook.add_argument("--port", type=int, default=8087)
    request = commands.add_parser("request")
    request.add_argument("file", type=Path)
    status = commands.add_parser("status")
    status.add_argument("order_id")
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
