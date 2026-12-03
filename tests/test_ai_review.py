from __future__ import annotations

import json

from fastapi.testclient import TestClient

from dock_check.adapters.db import store
from dock_check.app.review import build_context, execute_tool, run_review
from dock_check.app.service import execute_receipt
from dock_check.domain.receipts import SEED_FIELDS
from dock_check.iface import web
from dock_check.iface.settings_store import SettingsStore


def _fp() -> str:
    from dock_check.iface import web
    return web.review_task.config_fingerprint(web.settings_store.ai_config() or {})


class ReviewModel:
    def __init__(self, *, invalid_citation: bool = False):
        self.plan_calls = 0
        self.invalid_citation = invalid_citation

    def propose_fields(self, text: str):
        return {"fields": {}}

    def plan_receipt(self, context, history):
        self.plan_calls += 1
        if len(history) == 1:
            return {"action": "discrepancy_lines", "args": {"statuses": ["破损", "短少"]}, "reason": "先看异常行"}
        if len(history) == 2:
            return {"action": "claim_basis", "args": {}, "reason": "按单位汇总索赔依据"}
        return {"action": "finish", "args": {}, "reason": "异常和依据已足够"}

    def judge_receipt(self, context, history):
        source = "line:999.diff" if self.invalid_citation else "line:2.damaged"
        return {
            "severity": "high",
            "categories": ["破损", "短少"],
            "rationale": "A-200 破损 2 瓶，A-300 短少 1 箱，需要供应商确认补送。",
            "citations": [{"source": source}, {"source": "tool:2"}],
            "uncertainties": ["补送时间未在本单给出"],
        }

    def explain_receipt(self, context, history, judgment):
        return {
            "summary": "破损和短少都由实收与采购的差额算出，需按单位分别核对。",
            "points": ["A-200 可用数已扣除破损", "A-300 少 1 箱"],
            "citations": [{"source": "line:3.diff"}, {"source": "unit:瓶.usable"}],
            "uncertainty": "供应商是否认可箱规换算待确认",
        }

    def generate_claim(self, context, history, judgment, explanation):
        return {
            "title": "PO-2026-1130 到货差异说明（草稿）",
            "body": "A-200 洗手液破损 2 瓶，A-300 垃圾袋短少 1 箱。请供应商确认补送安排。",
            "citations": [{"source": "line:2.damaged"}, {"source": "line:3.diff"}],
        }

    def test_connection(self):
        return None


class ToolErrorModel(ReviewModel):
    def plan_receipt(self, context, history):
        self.plan_calls += 1
        if len(history) == 1:
            return {"action": "line_context", "args": {"line_no": 999}, "reason": "查一个不存在的行"}
        return {"action": "finish", "args": {}, "reason": "工具报错后改为结束"}


class CleanModel(ReviewModel):
    def plan_receipt(self, context, history):
        self.plan_calls += 1
        return {"action": "finish", "args": {}, "reason": "没有异常"}

    def judge_receipt(self, context, history):
        return {
            "severity": "none",
            "categories": [],
            "rationale": "所有行一致。",
            "citations": [{"source": "summary"}],
            "uncertainties": [],
        }


class ToolResultDrivenModel(ReviewModel):
    """同一个决策器只读 history 里的真实工具结果，再决定下一动作。"""

    def __init__(self):
        super().__init__()
        self.histories: list[list[dict]] = []

    def plan_receipt(self, context, history):
        self.plan_calls += 1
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

    def judge_receipt(self, context, history):
        return {
            "severity": "low",
            "categories": ["差异"],
            "rationale": "按工具轨迹判断。",
            "citations": [{"source": "summary"}],
            "uncertainties": [],
        }

    def explain_receipt(self, context, history, judgment):
        return {"summary": "工具返回决定后续路径。", "points": [], "citations": [], "uncertainty": ""}

    def generate_claim(self, context, history, judgment, explanation):
        return {"title": "差异草稿", "body": "根据工具结果生成的草稿。", "citations": []}


class PendingClaimModel(ReviewModel):
    def plan_receipt(self, context, history):
        self.plan_calls += 1
        return {"action": "claim_basis", "args": {}, "reason": "先看已确认的索赔依据"}

    def judge_receipt(self, context, history):
        return {
            "severity": "high",
            "categories": ["短少"],
            "rationale": "A-2 缺货 5 盒，A-3 短少 2 瓶；A-1 待登记。",
            "citations": [{"source": "line:1.counted"}, {"source": "line:2.diff"}],
            "uncertainties": [],
        }

    def explain_receipt(self, context, history, judgment):
        return {
            "summary": "已盘点行有短少；待登记行尚未盘点。",
            "points": ["A-2 缺货 5 盒", "A-3 短少 2 瓶"],
            "citations": [{"source": "unit:盒.short"}],
            "uncertainty": "",
        }

    def generate_claim(self, context, history, judgment, explanation):
        return {
            "title": "PO-PENDING 差异说明（草稿）",
            "body": "A-2 缺货 5 盒，A-3 短少 2 瓶；A-1 尚未盘点。",
            "citations": [{"source": "line:2.diff"}, {"source": "line:3.diff"}],
        }


def _pending_receipt_fields() -> dict[str, str]:
    return {
        "po_name": "PO-PENDING",
        "order": "sku,品名,数量,单位,箱规\nA-1,待盘纸巾,10,箱,1\nA-2,缺货手套,5,盒,1\nA-3,部分短少,8,瓶,1",
        "delivery1_name": "送货单 1",
        "delivery1": "sku,品名,数量,单位,破损,备注\nA-1,待盘纸巾,10,箱,0,\nA-2,缺货手套,5,盒,0,\nA-3,部分短少,8,瓶,0,",
        "delivery2_name": "",
        "delivery2": "",
        "damage": "",
        "actuals": "A-2,0\nA-3,6",
    }


def _seed_receipt() -> str:
    data = execute_receipt(SEED_FIELDS)
    store.save("dock-check", data["status"], data["fields"], data["result"], data["id"])
    return data["id"]


def _store(tmp_path) -> SettingsStore:
    return SettingsStore(tmp_path / "settings.json")


def test_review_requires_explicit_scope_confirmation(tmp_path, monkeypatch):
    receipt_id = _seed_receipt()
    settings = _store(tmp_path)
    settings.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", settings)
    called = {"value": False}

    def must_not_build(config):
        called["value"] = True
        raise AssertionError("未确认发送范围不能调用模型")

    monkeypatch.setattr(web, "build_model_client", must_not_build)
    client = TestClient(web.app)
    response = client.post(f"/app/receipts/{receipt_id}/review", data={"include_notes": "0"})
    assert response.status_code == 400
    assert "请先勾选确认发送范围" in response.text
    assert called["value"] is False


def test_review_trajectory_judgment_explanation_and_editable_claim(tmp_path, monkeypatch):
    receipt_id = _seed_receipt()
    settings = _store(tmp_path)
    settings.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", settings)
    model = ReviewModel()
    monkeypatch.setattr(web, "build_model_client", lambda config: model)
    client = TestClient(web.app)

    response = client.post(
        f"/app/receipts/{receipt_id}/review",
        data={"confirm_send": "1", "config_fingerprint": _fp(), "include_notes": "0"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    review_path = response.headers["location"]
    assert review_path.startswith("/app/reviews/")
    page = client.get(review_path)
    assert page.status_code == 200
    assert "破损" in page.text and "短少" in page.text
    assert "工具轨迹" in page.text
    assert "claim_basis" in page.text
    assert "PO-2026-1130" in page.text
    assert "A-200 洗手液破损 2 瓶" in page.text
    assert model.plan_calls == 3

    review_id = review_path.rsplit("/", 1)[-1]
    saved = client.post(
        f"/app/reviews/{review_id}/claim",
        data={
            "claim_body": "请贵司于本周内补送 A-300 垃圾袋 1 箱，并确认 A-200 破损 2 瓶的处理。",
            "expected_revision": "1",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    page = client.get("/app/reviews/" + review_id)
    assert "请贵司于本周内补送" in page.text
    export = client.get(f"/app/reviews/{review_id}.md")
    assert export.status_code == 200
    assert "请贵司于本周内补送" in export.text
    assert "工具轨迹" in export.text


def test_tool_error_is_recorded_and_plan_can_continue(tmp_path):
    receipt_id = _seed_receipt()
    data = execute_receipt(SEED_FIELDS)
    result = run_review(data["result"], ToolErrorModel(), receipt_id, "fake-model")
    assert result["tool_trace"][1]["tool"] == "line_context"
    assert "找不到行号 999" in result["tool_trace"][1]["error"]
    assert result["stop_reason"] == "finished"
    assert result["judgment"]["severity"] == "high"


def test_unlocatable_citation_is_dropped_not_repeated_as_fact(tmp_path):
    receipt_id = _seed_receipt()
    data = execute_receipt(SEED_FIELDS)
    result = run_review(data["result"], ReviewModel(invalid_citation=True), receipt_id, "fake-model")
    sources = [item["source"] for item in result["judgment"]["citations"]]
    assert "line:999.diff" not in sources
    assert any("line:999.diff" in item for item in result["judgment"]["uncertainties"])


def test_clean_receipt_ends_plan_without_extra_tool_calls(tmp_path):
    fields = {
        "po_name": "PO-CLEAN",
        "order": "sku,品名,数量,单位,箱规\nA-1,纸巾,10,包,1",
        "delivery1_name": "送货单 1",
        "delivery1": "sku,品名,数量,单位,破损,备注\nA-1,纸巾,10,包,0,齐",
        "delivery2_name": "",
        "delivery2": "",
        "damage": "",
        "actuals": "A-1,10",
    }
    data = execute_receipt(fields)
    result = run_review(data["result"], CleanModel(), data["id"], "fake-model")
    assert len(result["tool_trace"]) == 2
    assert result["tool_trace"][1]["tool"] == "finish"
    assert result["judgment"]["severity"] == "none"
    assert result["stop_reason"] == "finished"


def test_review_markdown_is_json_serializable_for_evidence(tmp_path):
    receipt_id = _seed_receipt()
    data = execute_receipt(SEED_FIELDS)
    result = run_review(data["result"], ReviewModel(), receipt_id, "fake-model")
    json.dumps(result, ensure_ascii=False)
    assert result["sent_scope"]["include_notes"] is False
    assert "照片" in result["sent_scope"]["excluded"]


def test_pending_line_is_not_counted_as_confirmed_short():
    data = execute_receipt(_pending_receipt_fields())
    context = build_context({**data["result"], "id": data["id"]})
    assert context["pending_count"] == 1

    pending = execute_tool("line_context", {"line_no": 1}, context)
    assert pending["pending"] is True
    assert pending["calculated"]["short"] == 0
    assert pending["calculated"]["confirmed"] is False
    assert "未计入短少" in pending["summary"]

    basis = execute_tool("claim_basis", {}, context)
    assert basis["pending_count"] == 1
    assert basis["pending_lines"][0]["line_no"] == 1
    assert all(item["line_no"] != 1 for item in basis["lines"])
    units = {item["unit"]: item for item in basis["units"]}
    assert units["盒"]["short"] == 5
    assert units["瓶"]["short"] == 2
    assert "另有 1 行待登记" in basis["summary"]

    result = run_review(data["result"], PendingClaimModel(), data["id"], "fake-model")
    assert result["pending_count"] == 1
    assert "待核实：1 行尚未盘点" in result["claim"]["body"]
    assert any("待登记" in item for item in result["judgment"]["uncertainties"])
    assert "待登记" in result["explanation"]["uncertainty"]


def test_stale_claim_save_returns_409_and_preserves_edit(tmp_path, monkeypatch):
    receipt_id = _seed_receipt()
    settings = _store(tmp_path)
    settings.save_ai("https://example.com/v1", "fake-model", "sk-test-1234")
    monkeypatch.setattr(web, "settings_store", settings)
    monkeypatch.setattr(web, "build_model_client", lambda config: ReviewModel())
    client = TestClient(web.app)
    response = client.post(
        f"/app/receipts/{receipt_id}/review",
        data={"confirm_send": "1", "config_fingerprint": _fp(), "include_notes": "0"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    review_id = response.headers["location"].rsplit("/", 1)[-1]

    first = client.post(
        f"/app/reviews/{review_id}/claim",
        data={"claim_body": "第一版：A-300 垃圾袋补 1 箱。", "expected_revision": "1"},
        follow_redirects=False,
    )
    assert first.status_code == 303

    stale = client.post(
        f"/app/reviews/{review_id}/claim",
        data={"claim_body": "第二版：旧页面编辑，必须保留。", "expected_revision": "1"},
        follow_redirects=False,
    )
    assert stale.status_code == 409
    assert "页面已更新（2）" in stale.text
    assert "第二版：旧页面编辑，必须保留。" in stale.text
    assert "你刚才的草稿已保留" in stale.text
    stored = store.get(review_id)
    assert stored is not None
    assert stored["result"]["claim"]["body"] == "第一版：A-300 垃圾袋补 1 箱。"
    assert stored["result"]["revision"] == 2

    recovered = client.post(
        f"/app/reviews/{review_id}/claim",
        data={"claim_body": "第二版：旧页面编辑，必须保留。", "expected_revision": "2"},
        follow_redirects=False,
    )
    assert recovered.status_code == 303
    stored = store.get(review_id)
    assert stored is not None
    assert stored["result"]["claim"]["body"] == "第二版：旧页面编辑，必须保留。"


def test_plan_reads_actual_tool_result_and_changes_next_action():
    seeded_data = execute_receipt(SEED_FIELDS)
    seeded_model = ToolResultDrivenModel()
    seeded = run_review(seeded_data["result"], seeded_model, seeded_data["id"], "fake-model")
    assert [step["tool"] for step in seeded["tool_trace"]] == [
        "receipt_context",
        "discrepancy_lines",
        "claim_basis",
        "finish",
    ]

    clean_fields = {
        "po_name": "PO-CLEAN",
        "order": "sku,品名,数量,单位,箱规\nA-1,纸巾,10,包,1",
        "delivery1_name": "送货单 1",
        "delivery1": "sku,品名,数量,单位,破损,备注\nA-1,纸巾,10,包,0,齐",
        "delivery2_name": "",
        "delivery2": "",
        "damage": "",
        "actuals": "A-1,10",
    }
    clean_data = execute_receipt(clean_fields)
    clean_model = ToolResultDrivenModel()
    clean = run_review(clean_data["result"], clean_model, clean_data["id"], "fake-model")
    assert [step["tool"] for step in clean["tool_trace"]] == [
        "receipt_context",
        "discrepancy_lines",
        "finish",
    ]

    seeded_last = seeded_model.histories[1][-1]
    clean_last = clean_model.histories[1][-1]
    assert seeded_last["tool"] == "discrepancy_lines"
    assert clean_last["tool"] == "discrepancy_lines"
    assert seeded_last["result"]["count"] > 0
    assert clean_last["result"]["count"] == 0
    assert seeded["stop_reason"] == "finished"
    assert clean["stop_reason"] == "finished"


class ObservationModel(ReviewModel):
    def plan_receipt(self, context, history):
        last = history[-1]
        if last["tool"] == "receipt_context":
            if "0 行异常" not in str((last.get("result") or {}).get("summary", "")):
                return {"action": "discrepancy_lines", "args": {}, "reason": "观察到问题"}
            return {"action": "finish", "args": {}, "reason": "未观察到问题"}
        return {"action": "finish", "args": {}, "reason": "结束"}


def test_same_planner_branches_on_real_tool_result():
    from test_ai_review import _pending_receipt_fields

    from dock_check.app.service import execute_receipt

    problem = run_review(
        execute_receipt(_pending_receipt_fields())["result"], ObservationModel(), "rec-problem", "fake-model"
    )
    clean_fields = {
        "po_name": "PO-CLEAN",
        "order": "sku,品名,数量,单位,箱规\nA-1,纸巾,10,箱,1",
        "delivery1_name": "送货单 1",
        "delivery1": "sku,品名,数量,单位,破损,备注\nA-1,纸巾,10,箱,0,",
        "delivery2_name": "",
        "delivery2": "",
        "damage": "",
        "actuals": "A-1,10",
    }
    clean = run_review(execute_receipt(clean_fields)["result"], ObservationModel(), "rec-clean", "fake-model")
    assert problem["tool_trace"][1]["tool"] == "discrepancy_lines"
    assert clean["tool_trace"][1]["tool"] == "finish"


class ErrorThenRecoverModel(ReviewModel):
    """第一次故意请求越界行，读到工具错误后才结束。"""

    def plan_receipt(self, context, history):
        last = history[-1]
        if last["tool"] == "receipt_context":
            return {"action": "line_context", "args": {"line_no": 999}, "reason": "先请求一个不存在的行"}
        if last.get("error"):
            return {"action": "finish", "args": {}, "reason": "已读到工具错误，停止规划"}
        raise AssertionError(f"未预期的历史：{last}")


def test_same_planner_recovers_from_controlled_tool_error():
    from test_ai_review import _pending_receipt_fields

    from dock_check.app.service import execute_receipt

    result = run_review(
        execute_receipt(_pending_receipt_fields())["result"],
        ErrorThenRecoverModel(),
        "rec-error",
        "fake-model",
    )
    assert result["tool_trace"][1]["tool"] == "line_context"
    assert "找不到行号" in result["tool_trace"][1]["error"]
    assert result["tool_trace"][2]["tool"] == "finish"
    assert result["stop_reason"] == "finished"
    assert result["judgment"]["severity"] in {"none", "low", "medium", "high"}
