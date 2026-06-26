from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from approval_gate.adapters.outbound.activities import ApprovalActivities
    from approval_gate.domain.approval import (
        ApprovalRequest, ApprovalStatus, ApprovedOrder, Decision, accepts_decision,
    )


@workflow.defn
class PurchaseOrderApproval:
    @workflow.init
    def __init__(self, request: ApprovalRequest) -> None:
        self.request = request
        self.decision: Decision | None = None
        self.current = ApprovalStatus("notifying")
        self.deadline = workflow.now() + timedelta(seconds=request.approval_seconds)

    @workflow.signal
    def record_decision(self, decision: Decision) -> None:
        if self.decision is not None or workflow.now() >= self.deadline:
            return
        if accepts_decision(self.request, decision):
            self.decision = decision

    @workflow.query
    def approval_status(self) -> ApprovalStatus:
        return self.current

    @workflow.run
    async def run(self, request: ApprovalRequest) -> ApprovalStatus:
        retry = RetryPolicy(maximum_attempts=5)
        await workflow.execute_activity_method(
            ApprovalActivities.post_approval_request,
            request,
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=retry,
        )
        self.current = ApprovalStatus("pending")
        if self.decision is None:
            remaining = self.deadline - workflow.now()
            if remaining > timedelta(0):
                try:
                    await workflow.wait_condition(lambda: self.decision is not None, timeout=remaining)
                except TimeoutError:
                    pass

        decision = self.decision
        if decision is None:
            self.current = ApprovalStatus("expired")
        elif decision.choice == "reject":
            self.current = ApprovalStatus("rejected", decision.actor_id, decision.action_ts)
        else:
            self.current = ApprovalStatus("committing", decision.actor_id, decision.action_ts)
            await workflow.execute_activity_method(
                ApprovalActivities.commit_purchase_order,
                ApprovedOrder(request, decision.actor_id, decision.action_ts),
                start_to_close_timeout=timedelta(seconds=10),
                retry_policy=retry,
            )
            self.current = ApprovalStatus("approved", decision.actor_id, decision.action_ts)
        return self.current
