"""Capture Dock Check v0.1.7 pending-line and stale-save UI evidence."""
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

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "assets" / "shots"
EVIDENCE = ROOT / "assets" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

PENDING_FIELDS = {
    "po_name": "PO-PENDING 待盘点样单",
    "order": "sku,品名,数量,单位,箱规\nA-1,待盘纸巾,10,箱,1\nA-2,缺货手套,5,盒,1\nA-3,部分短少,8,瓶,1",
    "delivery1_name": "送货单 1",
    "delivery1": "sku,品名,数量,单位,破损,备注\nA-1,待盘纸巾,10,箱,0,\nA-2,缺货手套,5,盒,0,\nA-3,部分短少,8,瓶,0,",
    "delivery2_name": "",
    "delivery2": "",
    "damage": "",
    "actuals": "A-2,0\nA-3,6",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shot(page, name: str, full_page: bool = True) -> dict:
    path = SHOTS / f"dock-check-v0.1.7-{name}.png"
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
        last = history[-1]
        if last["tool"] == "receipt_context":
            data = {"action": "discrepancy_lines", "args": {}, "reason": "先读取全部异常行"}
        elif last["tool"] == "discrepancy_lines":
            count = int(last.get("result", {}).get("count", -1))
            if count > 0:
                data = {"action": "claim_basis", "args": {}, "reason": f"实际返回 {count} 行异常，继续汇总依据"}
            else:
                data = {"action": "finish", "args": {}, "reason": "实际返回 0 行异常，资料已足够"}
        else:
            data = {"action": "finish", "args": {}, "reason": "依据已汇总，结束"}
    elif "Dock Check 判断" in system:
        data = {
            "severity": "high",
            "categories": ["短少", "待登记"],
            "rationale": "已盘点行中 A-2 缺货 5 盒、A-3 短少 2 瓶；A-1 尚未盘点，不能计入短少。",
            "citations": [
                {"source": "line:1.counted"}, {"source": "line:2.diff"}, {"source": "line:3.diff"},
            ],
            "uncertainties": ["A-1 尚未盘点，实收数量未知，需要先完成盘点"],
        }
    elif "Dock Check 解释" in system:
        data = {
            "summary": "A-2 和 A-3 已确认短少；A-1 仍待登记，数量未知。",
            "points": ["A-2 实收 0 盒，采购 5 盒", "A-3 实收 6 瓶，采购 8 瓶", "A-1 未填写实收，未计入短少"],
            "citations": [{"source": "unit:盒.short"}, {"source": "unit:瓶.short"}, {"source": "line:1.counted"}],
            "uncertainty": "A-1 盘点后才能确认是否存在短少",
        }
    elif "Dock Check 生成" in system:
        data = {
            "title": "PO-PENDING 到货差异说明（草稿）",
            "body": "致供应商：\n\n本单 A-2 缺货 5 盒，A-3 短少 2 瓶；A-1 尚未盘点，待盘点后再确认。",
            "citations": [{"source": "line:2.diff"}, {"source": "line:3.diff"}],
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
    parser.add_argument("--port", type=int, default=8784)
    parser.add_argument("--mock-port", type=int, default=8800)
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    SHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    mock = ThreadingHTTPServer(("127.0.0.1", args.mock_port), MockHandler)
    thread = threading.Thread(target=mock.serve_forever, daemon=True)
    thread.start()

    settings_path = ROOT / "data" / "settings.json"
    backup = settings_path.read_bytes() if settings_path.exists() else None
    tmpdir = Path(tempfile.mkdtemp(prefix="dock-check-v017-"))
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
        imported = httpx.post(f"{base}/app/import", data=PENDING_FIELDS, follow_redirects=False)
        checks["import_status"] = imported.status_code
        receipt_url = base + imported.headers["location"]
        record_id = receipt_url.rsplit("/", 1)[-1]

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
            checks["settings_saved"] = "已保存" in page.locator("body").inner_text()

            page.goto(f"{receipt_url}/review")
            page.check("input[name=confirm_send]")
            page.locator("button:has-text('开始 AI 复核')").click()
            page.wait_for_url("**/app/reviews/**")
            page.wait_for_load_state("networkidle")
            review_url = page.url
            review_id = review_url.rsplit("/", 1)[-1]
            body_text = page.locator("body").inner_text()
            checks["pending_warning_visible"] = "1 行待登记" in body_text and "未计入短少" in body_text
            checks["claim_has_pending_notice"] = "1 行尚未盘点" in page.locator("textarea[name=claim_body]").input_value()
            checks["tool_trace_count"] = page.locator("table.trace tbody tr").count()
            checks["review_widths_1280"] = widths(page)
            shots.append(shot(page, "review-pending-1280"))

            # Two clients open the same revision; the first saves, the second is stale.
            stale = desktop.new_page()
            stale.goto(review_url)
            stale.wait_for_load_state("networkidle")

            page.fill("textarea[name=claim_body]", "第一版：A-2 补 5 盒，A-3 补 2 瓶。")
            page.locator("button:has-text('保存草稿')").click()
            page.wait_for_load_state("networkidle")
            checks["first_save_banner"] = "索赔草稿已保存" in page.locator("body").inner_text()

            stale.fill("textarea[name=claim_body]", "第二版：旧页面编辑，必须保留。")
            with stale.expect_navigation() as response_info:
                stale.locator("button:has-text('保存草稿')").click()
            conflict_response = response_info.value
            conflict_text = stale.locator("body").inner_text()
            checks["conflict_http_status"] = conflict_response.status
            checks["conflict_visible"] = "页面已更新（2）" in conflict_text
            checks["conflict_preserved_input"] = (
                stale.locator("textarea[name=claim_body]").input_value() == "第二版：旧页面编辑，必须保留。"
            )
            shots.append(shot(stale, "review-conflict-409-1280"))

            md_before = desktop.request.get(f"{base}/app/reviews/{review_id}.md")
            checks["conflict_did_not_overwrite"] = (
                "第一版：A-2 补 5 盒，A-3 补 2 瓶。" in md_before.text()
                and "第二版：旧页面编辑，必须保留。" not in md_before.text()
            )

            stale.locator("button:has-text('保存草稿')").click()
            stale.wait_for_load_state("networkidle")
            checks["recovered_save_banner"] = "索赔草稿已保存" in stale.locator("body").inner_text()
            checks["recovered_body"] = (
                stale.locator("textarea[name=claim_body]").input_value() == "第二版：旧页面编辑，必须保留。"
            )
            shots.append(shot(stale, "review-recovered-1280"))

            md_after = desktop.request.get(f"{base}/app/reviews/{review_id}.md")
            md_path = EVIDENCE / "dock-check-v0.1.7-review.md"
            md_path.write_bytes(md_after.body())
            checks["review_md_status"] = md_after.status
            checks["review_md_bytes"] = len(md_after.body())
            checks["review_md_sha256"] = hashlib.sha256(md_after.body()).hexdigest()
            checks["recovered_md_has_second"] = "第二版：旧页面编辑，必须保留。" in md_after.text()

            mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mp = mobile.new_page()
            mp.goto(review_url)
            mp.wait_for_load_state("networkidle")
            checks["review_widths_390"] = widths(mp)
            checks["review_mobile_no_overflow"] = widths(mp)["doc"] == 390 and widths(mp)["body"] == 390
            checks["review_mobile_pending_warning"] = "1 行待登记" in mp.locator("body").inner_text()
            shots.append(shot(mp, "review-pending-390"))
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
        "version": "v0.1.7",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base,
        "record_id": record_id,
        "receipt_url": receipt_url,
        "review_url": review_url,
        "review_id": review_id,
        "checks": checks,
        "shots": shots,
    }
    (EVIDENCE / "dock-check-v0.1.7-review-ui.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


if __name__ == "__main__":
    result = main()
    print(json.dumps({k: v for k, v in result.items() if k != "shots"}, ensure_ascii=False, indent=2))
    print(f"shots={len(result['shots'])}")
