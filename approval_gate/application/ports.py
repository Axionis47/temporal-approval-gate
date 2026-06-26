"""External capabilities used by the approval workflow and its entry points."""

from typing import Protocol

from approval_gate.domain.approval import ApprovalRequest, ApprovalStatus, ApprovedOrder, Decision


class ApprovalNotices(Protocol):
    def post(self, request: ApprovalRequest) -> None: ...


class PurchaseOrders(Protocol):
    def commit(self, approved: ApprovedOrder) -> None: ...


class OrderConflict(ValueError):
    """The ledger already contains different terms for the same order."""


class ApprovalWorkflows(Protocol):
    async def start(self, request: ApprovalRequest) -> str: ...
    async def deliver(self, workflow_id: str, decision: Decision) -> bool: ...
    async def status(self, workflow_id: str) -> ApprovalStatus: ...
    async def result(self, workflow_id: str) -> ApprovalStatus: ...
