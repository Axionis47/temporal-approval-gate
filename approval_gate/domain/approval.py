"""Approval terms and decision rules independent of the workflow runtime."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class PurchaseOrder:
    order_id: str
    supplier: str
    amount_cents: int
    currency: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", self.order_id):
            raise ValueError("use letters, numbers, dashes, or underscores in the order ID")
        if not self.supplier.strip():
            raise ValueError("specify a supplier")
        if type(self.amount_cents) is not int or not 0 < self.amount_cents <= 2**63 - 1:
            raise ValueError("specify a positive amount in cents")
        if not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("use a three-letter currency code")


@dataclass(frozen=True)
class ApprovalRequest:
    order: PurchaseOrder
    workspace_id: str
    approver_ids: tuple[str, ...]
    approval_seconds: int
    nonce: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"T[A-Z0-9]+", self.workspace_id):
            raise ValueError("specify a Slack workspace ID")
        if not self.approver_ids or not all(re.fullmatch(r"[UW][A-Z0-9]+", user) for user in self.approver_ids):
            raise ValueError("specify at least one Slack user ID allowed to approve")
        if type(self.approval_seconds) is not int or self.approval_seconds <= 0:
            raise ValueError("specify a positive approval timeout in seconds")

    @property
    def workflow_id(self) -> str:
        return f"purchase-order:{self.order.order_id}"


@dataclass(frozen=True)
class Decision:
    workspace_id: str
    actor_id: str
    nonce: str
    choice: str
    action_ts: str


@dataclass(frozen=True)
class ApprovalStatus:
    state: str
    actor_id: str | None = None
    action_ts: str | None = None


@dataclass(frozen=True)
class ApprovedOrder:
    request: ApprovalRequest
    actor_id: str
    action_ts: str


def accepts_decision(request: ApprovalRequest, decision: Decision) -> bool:
    return (
        decision.choice in ("approve", "reject")
        and decision.workspace_id == request.workspace_id
        and decision.actor_id in request.approver_ids
        and decision.nonce == request.nonce
    )
