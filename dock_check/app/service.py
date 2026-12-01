"""应用用例：执行一次对账并保存。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from dock_check.domain.receipts import DomainError as ReceiptError
from dock_check.domain.receipts import build_session
from dock_check.domain.reconcile import DomainError, run


def execute(fields: dict[str, Any]) -> dict[str, Any]:
    """兼容 v0.1.1 的一次性对账；v0.1.4 主流程走 execute_receipt。"""
    result = run(fields)
    return {
        "id": uuid4().hex[:12],
        "kind": "dock-check",
        "status": result.get("status", "ok"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "fields": fields,
        "result": result,
        "summary": result.get("summary", ""),
    }


def execute_receipt(fields: dict[str, Any], record_id: str | None = None) -> dict[str, Any]:
    """建立一张待收货工作台；签收后再用 finalize。"""
    result = build_session(fields)
    return {
        "id": record_id or uuid4().hex[:12],
        "kind": "dock-check",
        "status": result["state"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "fields": result["fields"],
        "result": result,
        "summary": result["summary"],
    }


__all__ = ["execute", "execute_receipt", "DomainError", "ReceiptError"]

