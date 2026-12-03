"""FastAPI + Jinja 页面装配。"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from dock_check.adapters.db import RevisionConflict, init_db, store
from dock_check.adapters.model_api import OpenAICompatibleClient
from dock_check.app import review_task
from dock_check.app.assistant import generate_draft
from dock_check.app.review import ReviewError
from dock_check.app.service import execute, execute_receipt
from dock_check.domain.receipts import SEED_FIELDS, apply_count, build_session, finalize
from dock_check.domain.receipts import DomainError as ReceiptError
from dock_check.domain.reconcile import DomainError
from dock_check.iface.config import PRODUCT
from dock_check.iface.settings_store import SettingsError, SettingsStore
from dock_check.ports.model_client import ModelClient, ModelError

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = ROOT / "data" / "settings.json"
PHOTO_ROOT = ROOT / "data" / "photos"
SLUG = PRODUCT.get("slug") or PRODUCT.get("repo") or "dock-check"
KIND = PRODUCT.get("kind") or SLUG
settings_store = SettingsStore(SETTINGS_PATH)
TEMPLATES = Jinja2Templates(directory=str(ROOT / "templates"))
TEMPLATES.env.globals["config_fingerprint"] = (
    lambda: review_task.config_fingerprint(settings_store.ai_config() or {})
)
TEMPLATES.env.globals["current_destination"] = lambda: review_task.destination_label(settings_store.ai_config() or {})
TEMPLATES.env.globals["current_model"] = lambda: (settings_store.ai_config() or {}).get("model", "")
TEMPLATES.env.globals["p"] = PRODUCT
try:
    _dist_version = __import__("importlib.metadata", fromlist=["version"]).version
    PRODUCT["version"] = _dist_version(PRODUCT.get("slug") or PRODUCT["name"].lower())
except Exception:
    pass

app = FastAPI(title=PRODUCT["name"])
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")
init_db()

RECEIPT_FIELDS = (
    "po_name", "order", "delivery1_name", "delivery1", "delivery2_name", "delivery2", "damage", "actuals",
)


def load_settings() -> dict[str, Any]:
    return settings_store.read()


def save_settings(display_name: str, unit: str) -> None:
    settings_store.save_profile(display_name, unit)


def build_model_client(config: dict[str, str]) -> ModelClient:
    return OpenAICompatibleClient(
        config["base_url"],
        config["model"],
        config["api_key"],
        ROOT / "prompts" / f"{SLUG}_extract.md",
    )


def _save_draft(text: str) -> dict[str, Any]:
    config = settings_store.ai_config()
    if config is None:
        raise SettingsError("尚未保存完整的 Base URL、模型名和 Key")
    draft = generate_draft(text, build_model_client(config), PRODUCT["fields"], config["model"])
    draft_id = uuid4().hex[:12]
    store.save("assistant-draft", "draft", draft["fields"], draft, draft_id)
    draft["draft_id"] = draft_id
    return draft


def _form_values(form: Any, names: tuple[str, ...]) -> dict[str, str]:
    return {name: str(form.get(name, "")) for name in names}


def _index_context(values: dict[str, str], draft: dict[str, Any] | None = None, error: str = "") -> dict[str, Any]:
    records = store.list("dock-check", 20)
    sample = build_session(SEED_FIELDS)
    return {
        "values": values,
        "records": records,
        "open_records": [r for r in records if r.get("mode") == "receipt" and r.get("state") == "open"],
        "signed_records": [r for r in records if r.get("mode") == "receipt" and r.get("state") == "signed"],
        "sample": sample,
        "sample_fields": SEED_FIELDS,
        "draft": draft,
        "error": error,
    }


def _receipt(record_id: str) -> dict[str, Any] | None:
    rec = store.get(record_id)
    if rec is None or rec["result"].get("mode") != "receipt":
        return None
    return rec


def _latest_review(receipt_id: str) -> dict[str, Any] | None:
    for item in store.list("receipt-review", 100):
        if item.get("receipt_id") == receipt_id:
            return store.get(item["id"])
    return None


def _render_receipt(request: Request, rec: dict[str, Any], error: str = "", status_code: int = 200):
    return TEMPLATES.TemplateResponse(
        request, "receipt.html", {"rec": rec, "error": error, "photo_root": PHOTO_ROOT, "review": _latest_review(rec["id"])},
        status_code=status_code,
    )


async def _save_photo(record_id: str, line_no: int, upload: UploadFile | None) -> str:
    if upload is None or not getattr(upload, "filename", ""):
        return ""
    data = await upload.read()
    if not data:
        return ""
    if len(data) > 5 * 1024 * 1024:
        raise ReceiptError("照片不能超过 5 MB")
    content_type = (upload.content_type or "").lower()
    if content_type == "image/png":
        suffix = ".png"
    elif content_type in {"image/jpeg", "image/jpg"}:
        suffix = ".jpg"
    else:
        raise ReceiptError("只接受 JPG 或 PNG 照片")
    if suffix == ".jpg" and not data.startswith(b"\xff\xd8"):
        raise ReceiptError("文件内容不是 JPG")
    if suffix == ".png" and not data.startswith(b"\x89PNG"):
        raise ReceiptError("文件内容不是 PNG")
    folder = PHOTO_ROOT / record_id
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{line_no}{suffix}"
    (folder / name).write_bytes(data)
    return name


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    sample = build_session(SEED_FIELDS)
    return TEMPLATES.TemplateResponse(request, "landing.html", {"sample": sample})


@app.get("/app", response_class=HTMLResponse)
def workbench(request: Request):
    draft = None
    vals = {name: "" for name in RECEIPT_FIELDS}
    draft_id = request.query_params.get("draft")
    if draft_id:
        rec = store.get(draft_id)
        if rec and rec["kind"] == "assistant-draft":
            draft = rec
            vals.update({k: str(v) for k, v in rec["fields"].items() if k in RECEIPT_FIELDS})
    return TEMPLATES.TemplateResponse(request, "index.html", _index_context(vals, draft))


@app.post("/app/sample")
def sample_receipt():
    data = execute_receipt(SEED_FIELDS)
    store.save("dock-check", data["status"], data["fields"], data["result"], data["id"])
    return RedirectResponse(f"/app/receipts/{data['id']}", status_code=303)


@app.post("/app/import")
async def import_receipt(request: Request):
    form = await request.form()
    fields = _form_values(form, RECEIPT_FIELDS)
    try:
        data = execute_receipt(fields)
        store.save("dock-check", data["status"], data["fields"], data["result"], data["id"])
    except ReceiptError as exc:
        return TEMPLATES.TemplateResponse(request, "index.html", _index_context(fields, error=str(exc)), status_code=400)
    return RedirectResponse(f"/app/receipts/{data['id']}", status_code=303)


@app.post("/app/run")
async def run_product(request: Request):
    """v0.1.1 的单次对账入口，保留给旧记录和旧客户端。"""
    form = await request.form()
    fields: dict[str, Any] = {}
    for item in PRODUCT["fields"]:
        name = item["name"]
        upload = form.get(name)
        if isinstance(upload, UploadFile) and upload.filename:
            fields[name] = {"filename": upload.filename, "size": 0}
        else:
            fields[name] = str(form.get(name, ""))
    if not fields.get("delivery"):
        fields["delivery"] = str(form.get("delivery") or fields.get("delivery1", ""))
    try:
        data = execute(fields)
        store.save("dock-check", data["status"], data["fields"], data["result"], data["id"])
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(request, "index.html", _index_context(fields, error=str(exc)), status_code=400)
    return RedirectResponse(f"/app/records/{data['id']}", status_code=303)


@app.get("/app/receipts/{record_id}", response_class=HTMLResponse)
def receipt_detail(request: Request, record_id: str):
    rec = _receipt(record_id)
    if rec is None:
        return PlainTextResponse("收货单不存在", status_code=404)
    return _render_receipt(request, rec)


@app.get("/app/receipts/{record_id}/review", response_class=HTMLResponse)
def review_page(request: Request, record_id: str):
    rec = _receipt(record_id)
    if rec is None:
        return PlainTextResponse("收货单不存在", status_code=404)
    existing = None if request.query_params.get("new") == "1" else _latest_review(record_id)
    return TEMPLATES.TemplateResponse(request, "review.html", {
        "rec": rec, "review": existing, "ai": settings_store.ai_view(), "error": "", "saved": False,
    })


@app.post("/app/receipts/{record_id}/review")
def review_run(request: Request, record_id: str, confirm_send: str = Form(""), include_notes: str = Form(""), config_fingerprint: str = Form("")):
    rec = _receipt(record_id)
    if rec is None:
        return PlainTextResponse("收货单不存在", status_code=404)
    ai = settings_store.ai_view()
    if confirm_send != "1":
        return TEMPLATES.TemplateResponse(request, "review.html", {
            "rec": rec, "review": None, "ai": ai, "error": "请先勾选确认发送范围，再让模型复核。", "saved": False,
        }, status_code=400)
    config = settings_store.ai_config()
    if config is None or config_fingerprint != review_task.config_fingerprint(config):
        return PlainTextResponse("确认页已过期；请重新打开确认页后再发送。", status_code=409)
    if config is None:
        return TEMPLATES.TemplateResponse(request, "review.html", {
            "rec": rec, "review": None, "ai": ai, "error": "尚未保存完整的 Base URL、模型名和 Key；请先到模型设置，或继续手工核对。", "saved": False,
        })
    try:
        state = review_task.new_task(rec, config, f"review:{record_id}", record_id)
        state["options"] = {"include_notes": include_notes == "1"}
        state["fields"] = rec["fields"]
        state, _created = review_task.create_task(state)
        if state["status"] != "done":
            state = _drive_task(state, rec, config)
        if state["status"] != "done":
            return RedirectResponse(f"/app/review-tasks/{state['task_id']}", status_code=303)
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    except (ModelError, ReviewError) as exc:
        message = exc.message if isinstance(exc, ModelError) else str(exc)
        return TEMPLATES.TemplateResponse(request, "review.html", {
            "rec": rec, "review": None, "ai": ai, "error": message, "saved": False,
        })


def _drive_task(state: dict[str, Any], rec: dict[str, Any], config: dict[str, str]) -> dict[str, Any]:
    def save(st: dict[str, Any], expected: int) -> None:
        review_task.save_task(st, expected)

    state = review_task.drive(state, rec, build_model_client(config), config, save)
    if state["status"] == "done" and not state.get("review_id"):
        _save_completed_review(state)
        return state
    expected = int(state["version"])
    state["version"] = expected + 1
    review_task.save_task(state, expected)
    return state


def _save_completed_review(state: dict[str, Any]) -> str:
    if state.get("review_id"):
        return str(state["review_id"])
    review = dict(state.get("result") or {})
    review_id = f"review-{state['task_id']}"
    store.save(
        "receipt-review", "draft",
        state.get("fields") or {"source_record_id": state["run_id"], "revision": 1},
        review, review_id,
    )
    expected = int(state["version"])
    state["version"] = expected + 1
    state["review_id"] = review_id
    review_task.save_task(state, expected)
    return review_id


@app.get("/app/review-tasks/{task_id}", response_class=HTMLResponse)
def review_task_page(request: Request, task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return PlainTextResponse("复核任务不存在", status_code=404)
    return TEMPLATES.TemplateResponse(request, "review_task.html", {"task": state})


@app.post("/app/review-tasks/{task_id}/advance")
def review_task_advance(task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app/records", status_code=303)
    rec = _receipt(str(state["run_id"]))
    config = settings_store.ai_config()
    if rec is None or config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] == "done":
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    if state["status"] in ("paused", "failed"):
        try:
            review_task.resume_task(state)
        except review_task.TaskConflict:
            pass
        state = review_task.get_task(task_id) or state
    try:
        state = _drive_task(state, rec, config)
    except review_task.TaskConflict:
        state = review_task.get_task(task_id) or state
    if state["status"] == "done":
        return RedirectResponse(f"/app/reviews/{_save_completed_review(state)}", status_code=303)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/cancel")
def review_task_cancel(task_id: str):
    state = review_task.get_task(task_id)
    if state is not None and state["status"] in ("running", "paused", "failed"):
        try:
            review_task.cancel_task(state, int(state["version"]))
        except review_task.TaskConflict:
            pass
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/reconfirm")
def review_task_reconfirm(task_id: str, config_fingerprint: str = Form("")):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app/records", status_code=303)
    config = settings_store.ai_config()
    if config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] != "config_changed":
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if config_fingerprint != review_task.config_fingerprint(config):
        return PlainTextResponse("确认页已过期；请重新打开任务页后再确认。", status_code=409)
    expected = int(state["version"])
    state["version"] = expected + 1
    state["status"] = "running"
    state["config_fingerprint"] = review_task.config_fingerprint(config)
    state["destination"] = review_task.destination_label(config)
    state["model_label"] = config["model"]
    state["deadline_at"] = (datetime.now(timezone.utc) + review_task.TASK_TTL).isoformat()
    state["last_error"] = ""
    review_task.save_task(state, expected)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.post("/app/review-tasks/{task_id}/resume")
def review_task_resume(task_id: str):
    state = review_task.get_task(task_id)
    if state is not None:
        try:
            review_task.resume_task(state)
        except review_task.TaskConflict:
            pass
    return review_task_advance(task_id)


@app.get("/app/reviews/{review_id}.md", response_class=PlainTextResponse)
def review_markdown(review_id: str):
    review = store.get(review_id)
    if review is None or review["kind"] != "receipt-review":
        return PlainTextResponse("AI 复核记录不存在", status_code=404)
    return PlainTextResponse(_review_markdown(review), media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{review_id}.md"'})


@app.get("/app/reviews/{review_id}", response_class=HTMLResponse)
def review_detail(request: Request, review_id: str, saved: int = 0):
    review = store.get(review_id)
    if review is None or review["kind"] != "receipt-review":
        return PlainTextResponse("AI 复核记录不存在", status_code=404)
    rec = _receipt(str(review["result"].get("receipt_id", "")))
    if rec is None:
        return PlainTextResponse("原收货单不存在", status_code=404)
    return TEMPLATES.TemplateResponse(request, "review.html", {
        "rec": rec, "review": review, "ai": settings_store.ai_view(), "error": "", "saved": bool(saved),
    })


@app.post("/app/reviews/{review_id}/claim")
def save_claim(request: Request, review_id: str, claim_body: str = Form(""), expected_revision: int = Form(...)):
    review = store.get(review_id)
    if review is None or review["kind"] != "receipt-review":
        return PlainTextResponse("AI 复核记录不存在", status_code=404)
    body = claim_body.strip()
    if not body:
        return PlainTextResponse("索赔草稿不能为空", status_code=400)
    result = review["result"]
    result["claim"]["body"] = body[:6000]
    result["claim"]["edited_at"] = datetime.now(timezone.utc).isoformat()
    result["revision"] = int(result.get("revision", 1)) + 1
    try:
        store.update(review_id, expected_revision, "draft", review["fields"], result)
    except RevisionConflict as exc:
        current = store.get(review_id)
        if current is None or current["kind"] != "receipt-review":
            return PlainTextResponse("AI 复核记录不存在", status_code=404)
        rec = _receipt(str(current["result"].get("receipt_id", "")))
        if rec is None:
            return PlainTextResponse("原收货单不存在", status_code=404)
        # 不覆盖已保存版本；把本次输入挂回当前 revision，用户可直接再次保存。
        current["result"]["claim"]["body"] = body[:6000]
        return TEMPLATES.TemplateResponse(request, "review.html", {
            "rec": rec, "review": current, "ai": settings_store.ai_view(),
            "error": f"{exc}；你刚才的草稿已保留，可直接再次保存。", "saved": False,
        }, status_code=409)
    return RedirectResponse(f"/app/reviews/{review_id}?saved=1", status_code=303)


@app.post("/app/receipts/{record_id}/count")
async def receipt_count(request: Request, record_id: str, line_no: int = Form(...), actual: str = Form(...),
                       damaged: str = Form("0"), note: str = Form(""), photo: UploadFile | None = File(None),
                       expected_revision: int = Form(...)):
    rec = _receipt(record_id)
    if rec is None:
        return PlainTextResponse("收货单不存在", status_code=404)
    try:
        photo_name = await _save_photo(record_id, line_no, photo)
        result = apply_count(rec["result"], line_no, actual, damaged, note, photo_name)
        store.update(record_id, expected_revision, result["state"], rec["fields"], result)
    except RevisionConflict as exc:
        return _render_receipt(request, rec, str(exc), 409)
    except ReceiptError as exc:
        return _render_receipt(request, rec, str(exc), 400)
    return RedirectResponse(f"/app/receipts/{record_id}#line-{line_no}", status_code=303)


@app.post("/app/receipts/{record_id}/finalize")
def receipt_finalize(request: Request, record_id: str, signer: str = Form(""), note: str = Form(""),
                     expected_revision: int = Form(...)):
    rec = _receipt(record_id)
    if rec is None:
        return PlainTextResponse("收货单不存在", status_code=404)
    try:
        result = finalize(rec["result"], signer, note)
        store.update(record_id, expected_revision, result["state"], rec["fields"], result)
    except RevisionConflict as exc:
        return _render_receipt(request, rec, str(exc), 409)
    except ReceiptError as exc:
        return _render_receipt(request, rec, str(exc), 400)
    return RedirectResponse(f"/app/receipts/{record_id}", status_code=303)


@app.get("/app/receipts/{record_id}/print", response_class=HTMLResponse)
def receipt_print(request: Request, record_id: str):
    rec = _receipt(record_id)
    if rec is None:
        return PlainTextResponse("收货单不存在", status_code=404)
    return TEMPLATES.TemplateResponse(request, "receipt_print.html", {"rec": rec})


@app.get("/media/{record_id}/{filename}")
def receipt_photo(record_id: str, filename: str):
    rec = _receipt(record_id)
    if rec is None:
        return PlainTextResponse("照片不存在", status_code=404)
    line = next((x for x in rec["result"]["lines"] if x.get("photo") == filename), None)
    if line is None:
        return PlainTextResponse("照片不存在", status_code=404)
    path = PHOTO_ROOT / record_id / filename
    if not path.is_file():
        return PlainTextResponse("照片不存在", status_code=404)
    return FileResponse(path)


@app.get("/app/records", response_class=HTMLResponse)
def record_list(request: Request):
    return TEMPLATES.TemplateResponse(request, "list.html", {"records": store.list("dock-check", 40)})


@app.get("/app/records/{record_id}.md", response_class=PlainTextResponse)
def export_md(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return PlainTextResponse(_markdown(rec), media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{record_id}.md"'})


@app.get("/app/records/{record_id}.csv", response_class=PlainTextResponse)
def export_csv(record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    content = rec["result"].get("artifact", {}).get("content", "")
    if not content:
        rows = [{"label": m["label"], "value": m["value"]} for m in rec["result"].get("metrics", [])]
        out = io.StringIO()
        w = csv.DictWriter(out, fieldnames=["label", "value"])
        w.writeheader()
        w.writerows(rows)
        content = out.getvalue()
    return PlainTextResponse(content, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{record_id}.csv"'})


@app.get("/app/records/{record_id}", response_class=HTMLResponse)
def record_detail(request: Request, record_id: str):
    rec = store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    if rec["result"].get("mode") == "receipt":
        return RedirectResponse(f"/app/receipts/{record_id}", status_code=303)
    return TEMPLATES.TemplateResponse(request, "record.html", {"rec": rec})


def _markdown(rec: dict[str, Any]) -> str:
    lines = [f"# {rec['result']['title']}", "", rec["result"]["summary"], ""]
    for m in rec["result"].get("metrics", []):
        lines.append(f"- **{m['label']}**：{m['value']}")
    for section in rec["result"].get("sections", []):
        lines += ["", f"## {section['heading']}"]
        if section.get("type") == "table":
            lines.append("| " + " | ".join(section["columns"]) + " |")
            lines.append("| " + " | ".join("---" for _ in section["columns"]) + " |")
            for row in section["rows"]:
                lines.append("| " + " | ".join(str(v) for v in row) + " |")
        elif section.get("type") == "list":
            for item in section.get("items", []):
                lines.append(f"- {item}")
        else:
            lines.append(section.get("text", ""))
    return "\n".join(lines) + "\n"


def _review_markdown(review: dict[str, Any]) -> str:
    result = review["result"]
    judgment = result["judgment"]
    lines = [
        f"# {result['receipt_title']} · AI 复核", "",
        f"- 风险：{result.get('severity_label', judgment['severity'])}",
        f"- 类型：{'、'.join(judgment['categories']) or '无'}",
        f"- 模型：{result.get('model_label') or '未标注'}",
        f"- 停止原因：{result.get('stop_reason', '')}", "",
        "## 判断", "", judgment["rationale"], "",
    ]
    if judgment.get("citations"):
        lines += ["### 依据", ""]
        for item in judgment["citations"]:
            lines.append(f"- {item['label']}：{item['value']}（`{item['source']}`）")
        lines.append("")
    lines += ["## 解释", "", result["explanation"]["summary"], ""]
    for point in result["explanation"].get("points", []):
        lines.append(f"- {point}")
    if result["explanation"].get("uncertainty"):
        lines += ["", f"待核实：{result['explanation']['uncertainty']}"]
    lines += ["", "## 工具轨迹", ""]
    for step in result.get("tool_trace", []):
        state = f"失败：{step.get('error')}" if step.get("error") else step.get("summary", "")
        lines.append(f"{step['step']}. `{step['tool']}` — {state}")
    lines += ["", "## 索赔草稿", "", f"### {result['claim']['title']}", "", result["claim"]["body"], ""]
    if result["claim"].get("citations"):
        lines += ["### 草稿依据", ""]
        for item in result["claim"]["citations"]:
            lines.append(f"- {item['label']}：{item['value']}（`{item['source']}`）")
        lines.append("")
    lines += ["---", "", "草稿由模型生成，需人工核对；保存与导出不改变原收货单。"]
    return "\n".join(lines) + "\n"


@app.get("/app/assistant")
def assistant_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "assistant.html", {"p": PRODUCT, "ai": settings_store.ai_view(), "text": "", "proposal": None, "draft_id": "", "error": ""})


@app.post("/app/assistant")
def assistant_run(request: Request, text: str = Form("")):
    ai = settings_store.ai_view()
    try:
        draft = _save_draft(text)
    except SettingsError as exc:
        return TEMPLATES.TemplateResponse(request, "assistant.html", {"p": PRODUCT, "ai": ai, "text": text, "proposal": None, "draft_id": "", "error": str(exc)})
    except ModelError as exc:
        return TEMPLATES.TemplateResponse(request, "assistant.html", {"p": PRODUCT, "ai": ai, "text": text, "proposal": None, "draft_id": "", "error": exc.message})
    return TEMPLATES.TemplateResponse(request, "assistant.html", {"p": PRODUCT, "ai": ai, "text": text, "proposal": draft, "draft_id": draft["draft_id"], "error": ""})


@app.get("/app/me", response_class=HTMLResponse)
def me(request: Request):
    return TEMPLATES.TemplateResponse(request, "me.html", {"settings": load_settings()})


@app.get("/app/settings")
def settings_page(request: Request, saved: int = 0):
    return TEMPLATES.TemplateResponse(request, "settings.html", {
        "p": PRODUCT, "settings": load_settings(), "ai": settings_store.ai_view(), "saved": bool(saved),
    })


@app.post("/app/settings")
def save_profile(display_name: str = Form("本机用户"), unit: str = Form("件")):
    save_settings(display_name, unit)
    return RedirectResponse("/app/settings?saved=1", status_code=303)


@app.get("/app/settings/ai")
def ai_settings_page(request: Request, saved: int = 0):
    return TEMPLATES.TemplateResponse(request, "settings_ai.html", {"p": PRODUCT, "ai": settings_store.ai_view(), "error": "", "saved": bool(saved)})


@app.post("/app/settings/ai")
def save_ai(base_url: str = Form(""), model: str = Form(""), api_key: str = Form("")):
    settings_store.save_ai(base_url, model, api_key)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/test")
def test_ai(request: Request):
    config = settings_store.ai_config()
    if config is None:
        return TEMPLATES.TemplateResponse(request, "settings_ai.html", {"p": PRODUCT, "ai": settings_store.ai_view(), "error": "先保存 Base URL、模型名和 Key，再测试", "saved": False})
    try:
        build_model_client(config).test_connection()
    except (ModelError, SettingsError) as exc:
        message = exc.message if isinstance(exc, ModelError) else str(exc)
        settings_store.mark_test(False, message)
        return TEMPLATES.TemplateResponse(request, "settings_ai.html", {"p": PRODUCT, "ai": settings_store.ai_view(), "error": message, "saved": False})
    settings_store.mark_test(True)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/delete-key")
def delete_ai_key():
    settings_store.delete_key()
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "help.html", {})


