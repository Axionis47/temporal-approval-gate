import json
from urllib.request import Request, urlopen

from approval_gate.adapters.slack_controls import APPROVE, REJECT, button_value
from approval_gate.domain.approval import ApprovalRequest


class SlackNotices:
    def __init__(self, bot_token: str, channel: str) -> None:
        self.bot_token = bot_token
        self.channel = channel

    def post(self, request: ApprovalRequest) -> None:
        order = request.order
        units, cents = divmod(order.amount_cents, 100)
        text = (
            f"Approve purchase order {order.order_id} for {order.supplier}? "
            f"Amount {order.currency} {units:,}.{cents:02d}."
        )
        message = {
            "channel": self.channel,
            "text": text,
            "mrkdwn": False,
            "blocks": [
                {"type": "section", "text": {"type": "plain_text", "text": text}},
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": label},
                            "action_id": action_id,
                            "style": style,
                            "value": button_value(request),
                        }
                        for label, action_id, style in (
                            ("Approve", APPROVE, "primary"),
                            ("Reject", REJECT, "danger"),
                        )
                    ],
                },
            ],
        }
        call = Request(
            "https://slack.com/api/chat.postMessage",
            data=json.dumps(message).encode(),
            headers={"Authorization": f"Bearer {self.bot_token}", "Content-Type": "application/json"},
        )
        with urlopen(call, timeout=5) as response:
            result = json.load(response)
        if not result.get("ok"):
            raise RuntimeError(f"Slack refused to post the approval notice: {result.get('error', 'unknown')}")
