import json

from approval_gate.domain.approval import ApprovalRequest

APPROVE = "approve_purchase_order"
REJECT = "reject_purchase_order"


def button_value(request: ApprovalRequest) -> str:
    return json.dumps({"workflow_id": request.workflow_id, "nonce": request.nonce})
