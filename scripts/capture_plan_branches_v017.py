"""用同一决策器跑两张单，保存工具结果驱动下一动作的轨迹证据。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dock_check.app.review import run_review
from dock_check.app.service import execute_receipt
from dock_check.domain.receipts import SEED_FIELDS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "evidence" / "dock-check-v0.1.7-plan-branches.json"


class ToolResultDrivenModel:
    """本地确定性模型：第二轮只读 discrepancy_lines 的真实 count 决定分支。"""

    def __init__(self) -> None:
        self.histories: list[list[dict[str, Any]]] = []

    def propose_fields(self, text: str) -> dict[str, Any]:
        return {"fields": {}, "missing": [], "notes": []}

    def plan_receipt(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        self.histories.append(json.loads(json.dumps(history, ensure_ascii=False)))
        last = history[-1]
        if last["tool"] == "receipt_context":
            return {"action": "discrepancy_lines", "args": {}, "reason": "先读取全部异常行"}
        if last["tool"] == "discrepancy_lines":
            count = int(last.get("result", {}).get("count", -1))
            if count > 0:
                return {"action": "claim_basis", "args": {}, "reason": f"实际返回 {count} 行异常，继续汇总依据"}
            return {"action": "finish", "args": {}, "reason": "实际返回 0 行异常，资料已足够"}
        return {"action": "finish", "args": {}, "reason": "依据已汇总，结束"}

    def judge_receipt(self, context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "severity": "low",
            "categories": ["差异"],
            "rationale": "按工具轨迹判断。",
            "citations": [{"source": "summary"}],
            "uncertainties": [],
        }

    def explain_receipt(
        self, context: dict[str, Any], history: list[dict[str, Any]], judgment: dict[str, Any]
    ) -> dict[str, Any]:
        return {"summary": "工具返回决定后续路径。", "points": [], "citations": [], "uncertainty": ""}

    def generate_claim(
        self,
        context: dict[str, Any],
        history: list[dict[str, Any]],
        judgment: dict[str, Any],
        explanation: dict[str, Any],
    ) -> dict[str, Any]:
        return {"title": "差异草稿", "body": "根据工具结果生成的草稿。", "citations": []}

    def test_connection(self) -> None:
        return None


CLEAN_FIELDS = {
    "po_name": "PO-CLEAN",
    "order": "sku,品名,数量,单位,箱规\nA-1,纸巾,10,包,1",
    "delivery1_name": "送货单 1",
    "delivery1": "sku,品名,数量,单位,破损,备注\nA-1,纸巾,10,包,0,齐",
    "delivery2_name": "",
    "delivery2": "",
    "damage": "",
    "actuals": "A-1,10",
}


def branch(fields: dict[str, str]) -> tuple[dict[str, Any], ToolResultDrivenModel]:
    data = execute_receipt(fields)
    model = ToolResultDrivenModel()
    result = run_review(data["result"], model, data["id"], "local-tool-result-model")
    last = model.histories[1][-1]
    return {
        "receipt_id": data["id"],
        "po_name": data["result"]["po_name"],
        "tool_sequence": [step["tool"] for step in result["tool_trace"]],
        "stop_reason": result["stop_reason"],
        "second_plan_input_tail": last,
        "second_action": model.plan_receipt(last.get("context", {}), model.histories[1]),
        "trace": result["tool_trace"],
    }, model


def main() -> dict[str, Any]:
    seeded, seeded_model = branch(SEED_FIELDS)
    clean, clean_model = branch(CLEAN_FIELDS)
    out = {
        "version": "v0.1.7",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": "local deterministic ToolResultDrivenModel (no network, no API key)",
        "branches": {"seeded": seeded, "clean": clean},
        "assertions": {
            "same_decision_logic": "after discrepancy_lines: count>0 -> claim_basis; count==0 -> finish",
            "history_contains_actual_result": (
                seeded_model.histories[1][-1]["tool"] == "discrepancy_lines"
                and clean_model.histories[1][-1]["tool"] == "discrepancy_lines"
            ),
            "seeded_count": seeded_model.histories[1][-1]["result"]["count"],
            "clean_count": clean_model.histories[1][-1]["result"]["count"],
            "seeded_next_action": seeded["second_action"]["action"],
            "clean_next_action": clean["second_action"]["action"],
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    data = main()
    print(json.dumps(data["assertions"], ensure_ascii=False, indent=2))
    print(OUT)
