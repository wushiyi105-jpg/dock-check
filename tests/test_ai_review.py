from __future__ import annotations

import json

from fastapi.testclient import TestClient

from dock_check.adapters.db import store
from dock_check.app.review import run_review
from dock_check.app.service import execute_receipt
from dock_check.domain.receipts import SEED_FIELDS
from dock_check.iface import web
from dock_check.iface.settings_store import SettingsStore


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
        return {"severity": "none", "categories": [], "rationale": "所有行一致。", "citations": [{"source": "summary"}], "uncertainties": []}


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
        data={"confirm_send": "1", "include_notes": "0"},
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
        data={"claim_body": "请贵司于本周内补送 A-300 垃圾袋 1 箱，并确认 A-200 破损 2 瓶的处理。", "expected_revision": "1"},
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
