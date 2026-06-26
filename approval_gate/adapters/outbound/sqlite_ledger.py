from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from approval_gate.application.ports import OrderConflict
from approval_gate.domain.approval import ApprovalRequest, ApprovedOrder


class SqliteApprovalLedger:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS approval_notices (
                    workflow_id TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    PRIMARY KEY (workflow_id, nonce)
                );
                CREATE TABLE IF NOT EXISTS purchase_orders (
                    order_id TEXT PRIMARY KEY,
                    supplier TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    approved_by TEXT NOT NULL,
                    action_ts TEXT NOT NULL
                );
            """)

    def post(self, request: ApprovalRequest) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """
                INSERT INTO approval_notices VALUES (?, ?, ?)
                ON CONFLICT (workflow_id, nonce) DO NOTHING
                """,
                (request.workflow_id, request.nonce, json.dumps(asdict(request), sort_keys=True)),
            )

    def commit(self, approved: ApprovedOrder) -> None:
        order = approved.request.order
        terms = (order.supplier, order.amount_cents, order.currency, approved.actor_id, approved.action_ts)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (order_id) DO NOTHING",
                (order.order_id, *terms),
            )
            existing = db.execute(
                "SELECT supplier, amount_cents, currency, approved_by, action_ts FROM purchase_orders WHERE order_id = ?",
                (order.order_id,),
            ).fetchone()
            if existing != terms:
                raise OrderConflict(f"purchase order {order.order_id} already has different terms")
