"""Capture Dock Check v0.1.6 AI review evidence against a live server and mock model."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "assets" / "shots"
EVIDENCE = ROOT / "assets" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shot(page, name: str, version: str = "v0.1.6", full_page: bool = True) -> dict:
    path = SHOTS / f"dock-check-{version}-{name}.png"
    if full_page:
        page.add_style_tag(content=".top{position:static!important}")
    page.screenshot(path=str(path), full_page=full_page)
    box = page.evaluate("() => ({w: window.innerWidth, h: document.documentElement.scrollHeight})")
    return {
        "name": name,
        "file": str(path.relative_to(ROOT)).replace("\\", "/"),
        "width": box["w"],
        "height": box["h"],
        "bytes": path.stat().st_size,
        "sha256": sha(path),
    }


def widths(page) -> dict[str, int]:
    return page.evaluate(
        """() => ({
          inner: window.innerWidth,
          doc: document.documentElement.scrollWidth,
          body: document.body.scrollWidth
        })"""
    )


def mock_chat(payload: dict) -> dict:
    system = payload["messages"][0]["content"]
    user = json.loads(payload["messages"][1]["content"])
    if "Dock Check 规划" in system:
        history = user["history"]
        if len(history) == 1:
            data = {"action": "discrepancy_lines", "args": {"statuses": ["破损", "短少"]}, "reason": "先读取破损和短少行"}
        elif len(history) == 2:
            data = {"action": "claim_basis", "args": {}, "reason": "异常行已确认，按单位汇总索赔依据"}
        else:
            data = {"action": "finish", "args": {}, "reason": "异常和索赔依据已足够"}
    elif "Dock Check 判断" in system:
        data = {
            "severity": "high",
            "categories": ["破损", "短少"],
            "rationale": "A-200 破损 2 瓶，A-300 短少 1 箱，A-700 短少 2 瓶；按单位核对后才能签收。",
            "citations": [{"source": "line:2.damaged"}, {"source": "line:3.diff"}, {"source": "tool:2"}],
            "uncertainties": ["供应商是否认可箱规换算和补送时间，需要人工确认"],
        }
    elif "Dock Check 解释" in system:
        data = {
            "summary": "异常来自三个 SKU：A-200 破损 2 瓶，A-300 短少 1 箱，A-700 短少 2 瓶。",
            "points": ["A-200 可用数已扣除破损", "A-300 按箱规换算后少 1 箱", "A-700 实收 6 瓶，采购 8 瓶"],
            "citations": [{"source": "line:2.usable"}, {"source": "line:3.diff"}, {"source": "unit:瓶.usable"}],
            "uncertainty": "补送时间未在本单给出",
        }
    elif "Dock Check 生成" in system:
        data = {
            "title": "PO-2026-1130 到货差异说明（草稿）",
            "body": (
                "致供应商：\n\n本单到货核对发现以下差异：A-200 洗手液破损 2 瓶，"
                "A-300 垃圾袋短少 1 箱，A-700 洗洁精短少 2 瓶；A-500 厨房纸 2 箱未在采购单内。"
                "请确认破损处理方式，并安排短少补送。\n\n收货人：罗之之"
            ),
            "citations": [{"source": "line:2.damaged"}, {"source": "line:3.diff"}, {"source": "line:6.diff"}],
        }
    else:
        data = {"fields": {}, "missing": [], "notes": []}
    return {"choices": [{"message": {"content": json.dumps(data, ensure_ascii=False)}}]}


class MockHandler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        body = json.dumps(mock_chat(payload), ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):  # noqa: A002
        return


def wait_url(url: str, timeout: float = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.3)
    raise RuntimeError(f"服务未启动：{url}")


def main() -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8783)
    parser.add_argument("--mock-port", type=int, default=8799)
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    SHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    mock = ThreadingHTTPServer(("127.0.0.1", args.mock_port), MockHandler)
    thread = threading.Thread(target=mock.serve_forever, daemon=True)
    thread.start()

    settings_path = ROOT / "data" / "settings.json"
    backup = settings_path.read_bytes() if settings_path.exists() else None
    tmpdir = Path(tempfile.mkdtemp(prefix="dock-check-v016-"))
    env = os.environ.copy()
    env["DOCK_CHECK_DB"] = str(tmpdir / "dock-check.db")
    env["PYTHONPATH"] = str(ROOT)
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "dock_check.iface.web:app", "--host", "127.0.0.1", "--port", str(args.port)],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    checks: dict = {}
    shots: list[dict] = []
    try:
        wait_url(f"{base}/app")
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=EDGE, headless=True)
            desktop = browser.new_context(viewport={"width": 1280, "height": 900})
            page = desktop.new_page()
            page.goto(f"{base}/app/settings/ai")
            page.fill("input[name=base_url]", f"http://127.0.0.1:{args.mock_port}/v1")
            page.fill("input[name=model]", "mock-review-model")
            page.fill("input[name=api_key]", "sk-mock-1234")
            page.locator("button:has-text('保存')").click()
            page.wait_for_load_state("networkidle")
            checks["settings_saved"] = "已保存" in page.locator("body").inner_text() or "sk-mock" not in page.content()

            page.goto(f"{base}/app")
            page.wait_for_load_state("networkidle")
            page.locator("button:has-text('用这张样例开始收货')").click()
            page.wait_for_url("**/app/receipts/**")
            page.wait_for_load_state("networkidle")
            receipt_url = page.url
            record_id = receipt_url.rsplit("/", 1)[-1]
            page.get_by_role("link", name="AI 复核差异").click()
            page.wait_for_load_state("networkidle")
            checks["consent_default_notes_unchecked"] = page.locator("input[name=include_notes]").is_checked() is False
            checks["consent_has_scope"] = "不会发送" in page.locator("body").inner_text()
            shots.append(shot(page, "review-consent-1280"))

            # Without the confirmation checkbox the server must return 400 and not call the model.
            error_page = desktop.new_page()
            error_page.goto(page.url)
            error_page.evaluate("document.querySelector('input[name=confirm_send]').removeAttribute('required')")
            error_page.locator("button:has-text('开始 AI 复核')").click()
            error_page.wait_for_load_state("networkidle")
            checks["confirm_error_status"] = "请先勾选确认发送范围" in error_page.locator("body").inner_text()
            shots.append(shot(error_page, "review-confirm-error-1280"))
            error_page.close()

            page.check("input[name=confirm_send]")
            page.locator("button:has-text('开始 AI 复核')").click()
            page.wait_for_url("**/app/reviews/**")
            page.wait_for_load_state("networkidle")
            review_url = page.url
            review_id = review_url.rsplit("/", 1)[-1]
            body_text = page.locator("body").inner_text()
            checks["review_has_judgment"] = "判断" in body_text and "高" in body_text
            checks["review_has_explanation"] = "解释" in body_text and "A-200" in body_text
            checks["review_has_claim"] = "索赔 / 差异说明草稿" in body_text
            checks["review_has_tool_trace"] = "工具轨迹" in body_text and "claim_basis" in body_text
            checks["review_has_citations"] = page.locator("code").count() >= 3
            checks["review_widths_1280"] = widths(page)
            shots.append(shot(page, "review-1280"))

            page.fill("textarea[name=claim_body]", "请贵司于本周内补送 A-300 垃圾袋 1 箱，并确认 A-200 破损 2 瓶的处理。")
            page.locator("button:has-text('保存草稿')").click()
            page.wait_for_load_state("networkidle")
            checks["claim_saved_banner"] = "索赔草稿已保存" in page.locator("body").inner_text()
            checks["claim_edit_persisted"] = "请贵司于本周内补送" in page.locator("textarea[name=claim_body]").input_value()
            shots.append(shot(page, "review-saved-1280"))

            mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mp = mobile.new_page()
            mp.goto(review_url)
            mp.wait_for_load_state("networkidle")
            checks["review_widths_390"] = widths(mp)
            checks["review_mobile_no_overflow"] = widths(mp)["doc"] == 390 and widths(mp)["body"] == 390
            checks["review_mobile_has_claim"] = "索赔 / 差异说明草稿" in mp.locator("body").inner_text()
            shots.append(shot(mp, "review-390"))

            request = desktop.request
            md = request.get(f"{base}/app/reviews/{review_id}.md")
            md_path = EVIDENCE / "dock-check-v0.1.6-review.md"
            md_path.write_bytes(md.body())
            checks["review_md_status"] = md.status
            checks["review_md_bytes"] = len(md.body())
            checks["review_md_sha256"] = hashlib.sha256(md.body()).hexdigest()

            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        mock.shutdown()
        if backup is None:
            settings_path.unlink(missing_ok=True)
        else:
            settings_path.parent.mkdir(parents=True, exist_ok=True)
            settings_path.write_bytes(backup)
        shutil.rmtree(tmpdir, ignore_errors=True)

    out = {
        "version": "v0.1.6",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base,
        "record_id": record_id,
        "receipt_url": receipt_url,
        "review_url": review_url,
        "review_id": review_id,
        "checks": checks,
        "shots": shots,
    }
    (EVIDENCE / "dock-check-v0.1.6-review-ui.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


if __name__ == "__main__":
    result = main()
    print(json.dumps({k: v for k, v in result.items() if k != "shots"}, ensure_ascii=False, indent=2))
    print(f"shots={len(result['shots'])}")
