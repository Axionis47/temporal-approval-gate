import hmac
import json
import re
from time import time
from typing import Callable
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request

from approval_gate.adapters.slack_controls import APPROVE, REJECT
from approval_gate.application.ports import ApprovalWorkflows
from approval_gate.domain.approval import Decision

MAX_BODY_BYTES = 128 * 1024
SIGNATURE_WINDOW_SECONDS = 300


def verify_signature(body: bytes, timestamp: str, supplied: str, secret: bytes, now: float) -> bool:
    if not re.fullmatch(r"[0-9]{1,12}", timestamp):
        return False
    if abs(now - int(timestamp)) > SIGNATURE_WINDOW_SECONDS:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = b"v0=" + hmac.digest(secret, base, "sha256").hex().encode()
    return hmac.compare_digest(expected, supplied.encode())


def parse_action(body: bytes) -> tuple[str, Decision]:
    form = parse_qs(body.decode(), strict_parsing=True)
    (payload_json,) = form["payload"]
    payload = json.loads(payload_json)
    if payload["type"] != "block_actions":
        raise ValueError("expected block_actions")
    (action,) = payload["actions"]
    if action["type"] != "button":
        raise ValueError("expected a button action")
    correlation = json.loads(action["value"])
    workflow_id = correlation["workflow_id"]
    nonce = correlation["nonce"]
    workspace = payload["team"]["id"]
    actor = payload["user"]["id"]
    action_ts = action["action_ts"]
    fields = (
        (workflow_id, r"purchase-order:[A-Za-z0-9][A-Za-z0-9_-]{0,63}"),
        (nonce, r"[A-Za-z0-9_-]{32}"),
        (workspace, r"T[A-Z0-9]+"),
        (actor, r"[UW][A-Z0-9]+"),
        (action_ts, r"[0-9]{1,12}\.[0-9]{1,12}"),
    )
    if any(not isinstance(value, str) or not re.fullmatch(pattern, value) for value, pattern in fields):
        raise ValueError("invalid action fields")
    choice = {APPROVE: "approve", REJECT: "reject"}[action["action_id"]]
    return workflow_id, Decision(workspace, actor, nonce, choice, action_ts)


def create_app(
    workflows: ApprovalWorkflows,
    signing_secret: str,
    clock: Callable[[], float] = time,
) -> FastAPI:
    app = FastAPI(title="Purchase Order Approval Webhook")
    secret = signing_secret.encode()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ready"}

    @app.post("/slack/actions")
    async def receive_action(request: Request) -> dict[str, str]:
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_BODY_BYTES:
                raise HTTPException(413, "Slack callback is too large")
        raw = bytes(body)
        if not verify_signature(
            raw,
            request.headers.get("x-slack-request-timestamp", ""),
            request.headers.get("x-slack-signature", ""),
            secret,
            clock(),
        ):
            raise HTTPException(401, "invalid Slack signature or timestamp")

        try:
            workflow_id, decision = parse_action(raw)
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(400, "invalid Slack approval callback") from error

        queued = await workflows.deliver(workflow_id, decision)
        return {"status": "received" if queued else "workflow_inactive"}

    return app
