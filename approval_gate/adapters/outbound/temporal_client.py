from datetime import timedelta

from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.service import RPCError, RPCStatusCode

from approval_gate.adapters.outbound.temporal_workflow import PurchaseOrderApproval
from approval_gate.domain.approval import ApprovalRequest, ApprovalStatus, Decision


class TemporalApprovals:
    def __init__(self, client: Client, task_queue: str) -> None:
        self.client = client
        self.task_queue = task_queue

    async def start(self, request: ApprovalRequest) -> str:
        await self.client.start_workflow(
            PurchaseOrderApproval.run,
            request,
            id=request.workflow_id,
            task_queue=self.task_queue,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
        return request.workflow_id

    async def deliver(self, workflow_id: str, decision: Decision) -> bool:
        handle = self.client.get_workflow_handle(workflow_id)
        try:
            await handle.signal(
                PurchaseOrderApproval.record_decision, decision, rpc_timeout=timedelta(seconds=2)
            )
        except RPCError as error:
            if error.status == RPCStatusCode.NOT_FOUND:
                return False
            raise
        return True

    async def status(self, workflow_id: str) -> ApprovalStatus:
        return await self.client.get_workflow_handle(workflow_id).query(
            PurchaseOrderApproval.approval_status, rpc_timeout=timedelta(seconds=5)
        )

    async def result(self, workflow_id: str) -> ApprovalStatus:
        return await self.client.get_workflow_handle(workflow_id, result_type=ApprovalStatus).result()
