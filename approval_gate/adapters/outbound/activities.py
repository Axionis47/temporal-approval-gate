from temporalio import activity
from temporalio.exceptions import ApplicationError

from approval_gate.application.ports import ApprovalNotices, OrderConflict, PurchaseOrders
from approval_gate.domain.approval import ApprovalRequest, ApprovedOrder


class ApprovalActivities:
    def __init__(self, notices: ApprovalNotices, orders: PurchaseOrders) -> None:
        self.notices = notices
        self.orders = orders

    @activity.defn
    def post_approval_request(self, request: ApprovalRequest) -> None:
        self.notices.post(request)

    @activity.defn
    def commit_purchase_order(self, approved: ApprovedOrder) -> None:
        try:
            self.orders.commit(approved)
        except OrderConflict as error:
            raise ApplicationError(str(error), type="OrderConflict", non_retryable=True) from error
