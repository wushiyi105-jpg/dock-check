"""FastAPI + Jinja 页面装配。"""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from dock_check.adapters.db import RevisionConflict, init_db, store
from dock_check.adapters.model_api import OpenAICompatibleClient
from dock_check.app.assistant import generate_draft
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
TEMPLATES.env.globals["p"] = PRODUCT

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


def _render_receipt(request: Request, rec: dict[str, Any], error: str = "", status_code: int = 200):
    return TEMPLATES.TemplateResponse(
        request, "receipt.html", {"rec": rec, "error": error, "photo_root": PHOTO_ROOT},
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
