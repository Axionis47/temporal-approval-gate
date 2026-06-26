"""Exercise approval, worker restart, deadline, and signed webhook behavior."""

import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
import hmac
import json
import os
from pathlib import Path
from secrets import token_hex
import socket
import sqlite3
import subprocess
import sys
import tempfile
from time import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from temporalio.client import Client
from temporalio.service import RPCError

from approval_gate.adapters.outbound.sqlite_ledger import SqliteApprovalLedger
from approval_gate.adapters.outbound.temporal_client import TemporalApprovals
from approval_gate.adapters.slack_controls import APPROVE, REJECT, button_value
from approval_gate.bootstrap import load_request
from approval_gate.domain.approval import ApprovedOrder

ROOT = Path(__file__).resolve().parent


def signed_callback(
    url, request, secret, *, actor="UAPPROVER1", workspace="TDEMO1", action=APPROVE,
    action_ts="1750000000.000100", timestamp=None, value=None,
):
    body = urlencode({"payload": json.dumps({
        "type": "block_actions",
        "team": {"id": workspace},
        "user": {"id": actor},
        "actions": [{
            "type": "button", "action_id": action, "action_ts": action_ts,
            "value": button_value(request) if value is None else value,
        }],
    })}).encode()
    recorded_at = str(timestamp if timestamp is not None else int(time()))
    digest = hmac.digest(secret.encode(), b"v0:" + recorded_at.encode() + b":" + body, "sha256").hex()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Slack-Request-Timestamp": recorded_at,
        "X-Slack-Signature": f"v0={digest}",
    }
    try:
        with urlopen(Request(url, data=body, headers=headers), timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def launch(*args, env, log):
    return subprocess.Popen(
        [sys.executable, "-m", "approval_gate.bootstrap", *args],
        cwd=ROOT, env=env, stdout=log, stderr=log,
    )


def stop(process, *, crash=False):
    if process.poll() is None:
        if crash:
            process.kill()
        else:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


async def wait_for_webhook(base_url, process):
    async with asyncio.timeout(12):
        while process.poll() is None:
            try:
                with urlopen(f"{base_url}/health", timeout=1) as response:
                    if response.status == 200:
                        return
            except URLError:
                pass
            await asyncio.sleep(0.1)
    raise RuntimeError("webhook process exited during startup")


async def pending(workflows, request):
    async with asyncio.timeout(18):
        while True:
            try:
                if (await workflows.status(request.workflow_id)).state == "pending":
                    return
            except RPCError:
                pass
            await asyncio.sleep(0.1)


def orders(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT order_id, amount_cents, approved_by FROM purchase_orders").fetchall()


async def verify(temp: Path) -> None:
    secret = token_hex(32)
    queue = f"approval-verify-{token_hex(6)}"
    ledger = temp / "ledger.sqlite"
    env = os.environ | {
        "SLACK_SIGNING_SECRET": secret,
        "APPROVAL_TASK_QUEUE": queue,
        "APPROVAL_LEDGER": str(ledger),
        "SLACK_BOT_TOKEN": "",
        "SLACK_CHANNEL": "",
    }
    with socket.socket() as port_picker:
        port_picker.bind(("127.0.0.1", 0))
        port = str(port_picker.getsockname()[1])
    base_url = f"http://127.0.0.1:{port}"
    url = f"{base_url}/slack/actions"
    client = await Client.connect(
        env.get("TEMPORAL_ADDRESS", "127.0.0.1:7233"),
        namespace=env.get("TEMPORAL_NAMESPACE", "default"),
    )
    workflows = TemporalApprovals(client, queue)
    request = load_request(ROOT / "fixtures" / "order.json")
    request = replace(request, order=replace(request.order, order_id=f"PO-1042-{token_hex(4)}"))

    with (temp / "process.log").open("w+") as log:
        worker = launch("worker", env=env, log=log)
        webhook = launch("webhook", "--port", port, env=env, log=log)
        try:
            await wait_for_webhook(base_url, webhook)
            await workflows.start(request)
            await pending(workflows, request)
            assert orders(ledger) == []

            assert signed_callback(url, request, "invalid-secret")[0] == 401
            assert signed_callback(url, request, secret, timestamp=int(time()) - 301)[0] == 401
            assert signed_callback(url, request, secret, value="not-json")[0] == 400
            assert signed_callback(url, request, secret, actor="UUNAUTHORIZED")[0] == 200
            assert signed_callback(url, request, secret, workspace="TOTHER1")[0] == 200
            wrong_nonce = replace(request, nonce="a" * 32)
            assert signed_callback(url, wrong_nonce, secret)[0] == 200
            await pending(workflows, request)
            assert orders(ledger) == []
            print("PASS: invalid callbacks rejected. Mismatched actor, workspace, and request cannot commit.")

            stop(worker, crash=True)
            assert orders(ledger) == []
            timestamp = int(time())
            for _ in range(2):
                assert signed_callback(url, request, secret, timestamp=timestamp) == (
                    200, {"status": "received"},
                )
            worker = launch("worker", env=env, log=log)
            result = await asyncio.wait_for(workflows.result(request.workflow_id), timeout=15)
            assert result.state == "approved" and result.actor_id == "UAPPROVER1"
            assert orders(ledger) == [(request.order.order_id, 5_000_000, "UAPPROVER1")]
            saved_approval = ApprovedOrder(request, result.actor_id, result.action_ts)
            SqliteApprovalLedger(ledger).commit(saved_approval)
            assert signed_callback(url, request, secret, timestamp=timestamp) == (
                200, {"status": "workflow_inactive"},
            )
            print("PASS: replay committed one USD 50,000.00 order after a worker crash and duplicate approval.")

            rejected = replace(request, order=replace(request.order, order_id=f"PO-reject-{token_hex(4)}"))
            await workflows.start(rejected)
            await pending(workflows, rejected)
            assert signed_callback(url, rejected, secret, action=REJECT)[0] == 200
            result = await asyncio.wait_for(workflows.result(rejected.workflow_id), timeout=10)
            assert result.state == "rejected" and result.actor_id == "UAPPROVER1"

            expiring = replace(
                request, order=replace(request.order, order_id=f"PO-expire-{token_hex(4)}"),
                approval_seconds=2,
            )
            await workflows.start(expiring)
            result = await asyncio.wait_for(workflows.result(expiring.workflow_id), timeout=10)
            assert result.state == "expired"
            assert signed_callback(url, expiring, secret) == (200, {"status": "workflow_inactive"})
            assert orders(ledger) == [(request.order.order_id, 5_000_000, "UAPPROVER1")]
            print("PASS: rejection and deadline expiry both leave the ledger unchanged")

            history = await client.get_workflow_handle(request.workflow_id).fetch_history(
                rpc_timeout=timedelta(seconds=5)
            )
            finishes = sum(event.HasField("activity_task_completed_event_attributes") for event in history.events)
            assert finishes == 2, f"expected notice and commit completion, found {finishes}"
        except BaseException:
            log.seek(0)
            sys.stderr.write(log.read())
            raise
        finally:
            stop(worker)
            stop(webhook)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="approval-gate-") as directory:
        asyncio.run(verify(Path(directory)))
