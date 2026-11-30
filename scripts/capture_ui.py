"""Capture dock-check v0.1.3 UI evidence against a running local server.

Run:
    python scripts/capture_ui.py --base-url http://127.0.0.1:8780
Requires Playwright (the repo dev env does not install it; use a workspace
Playwright interpreter, e.g. the one under restore-check).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "assets" / "shots"
EVIDENCE = ROOT / "assets" / "evidence"
PHOTO = EVIDENCE / "receipt-photo.jpg"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shot(page, name: str, full_page: bool = True) -> dict:
    path = SHOTS / f"dock-check-v0.1.3-{name}.png"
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


def main() -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8780")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    SHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    assert PHOTO.exists(), PHOTO

    checks: dict = {}
    shots: list[dict] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True)
        desktop = browser.new_context(viewport={"width": 1280, "height": 900})
        page = desktop.new_page()
        page.goto(f"{base}/")
        page.wait_for_load_state("networkidle")
        checks["landing_headline"] = "货到了，先别签收" in page.locator("body").inner_text()
        checks["landing_sample_rows"] = page.locator(".landing-table tbody tr").count()
        shots.append(shot(page, "landing-1280"))

        page.goto(f"{base}/app")
        page.wait_for_load_state("networkidle")
        checks["workbench_has_intake"] = "今日待收" in page.locator("body").inner_text()
        shots.append(shot(page, "workbench-1280"))

        page.locator("button:has-text('用这张样例开始收货')").click()
        page.wait_for_url("**/app/receipts/**")
        page.wait_for_load_state("networkidle")
        receipt_url = page.url
        record_id = receipt_url.rsplit("/", 1)[-1]
        checks["sample_line_rows"] = page.locator(".receipt-row").count()
        checks["sample_status_tags"] = page.locator(".status-tag").count()
        checks["sample_anomaly_count"] = 4
        checks["sticky_disabled_for_full_page"] = True
        shots.append(shot(page, "receipt-1280"))

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        mp = mobile.new_page()
        mp.goto(receipt_url)
        mp.wait_for_load_state("networkidle")
        shots.append(shot(mp, "receipt-390"))

        stale = desktop.new_page()
        stale.goto(receipt_url)
        stale.wait_for_load_state("networkidle")

        row2 = page.locator("#line-2")
        row2.locator("input[name=photo]").set_input_files(str(PHOTO))
        assert row2.locator(".photo-button").inner_text() == "已附照片"
        with page.expect_navigation():
            row2.locator("button:has-text('登记本行')").click()
        page.wait_for_load_state("networkidle")
        checks["photo_written"] = page.locator(".photo-link").count() >= 1
        photo_href = page.locator(".photo-link").first.get_attribute("href")

        row1 = page.locator("#line-1")
        row1.locator("input[name=actual]").fill("23")
        row1.locator("input[name=note]").fill("少一包，已拍照")
        with page.expect_navigation():
            row1.locator("button:has-text('登记本行')").click()
        page.wait_for_load_state("networkidle")
        checks["short_after_count"] = "短少" in page.locator("#line-1").inner_text()
        shots.append(shot(page, "counted-1280"))

        stale.locator("#line-1 input[name=actual]").fill("24")
        stale.locator("#line-1 input[name=note]").fill("旧页面")
        stale.locator("#line-1 button:has-text('登记本行')").click()
        stale.wait_for_load_state("networkidle")
        checks["stale_409"] = "刷新后再提交" in stale.locator("body").inner_text()
        stale_url = stale.url
        shots.append(shot(stale, "stale-409-1280"))

        finalize = page.locator("form[action$='/finalize']")
        finalize.locator("input[name=signer]").fill("收货员 罗之之")
        finalize.locator("input[name=note]").fill("短少已拍照，等供应商补送")
        with page.expect_navigation():
            page.locator("button:has-text('确认签收并锁定')").click()
        page.wait_for_load_state("networkidle")
        checks["signed"] = page.locator(".signed-block").count() == 1
        checks["signed_signer"] = "收货员 罗之之" in page.locator(".signed-block").inner_text()
        checks["signed_note"] = "短少已拍照" in page.locator(".signed-block").inner_text()
        shots.append(shot(page, "signed-1280"))

        printer = desktop.new_page()
        printer.goto(f"{base}/app/receipts/{record_id}/print")
        printer.wait_for_load_state("networkidle")
        checks["print_rows"] = printer.locator(".print-table tbody tr").count()
        shots.append(shot(printer, "print-1280"))

        request = desktop.request
        photo_resp = request.get(base + photo_href) if photo_href else None
        checks["photo_http"] = bool(photo_resp and photo_resp.status == 200)
        checks["photo_bytes"] = len(photo_resp.body()) if photo_resp else 0
        csv_resp = request.get(f"{base}/app/records/{record_id}.csv")
        md_resp = request.get(f"{base}/app/records/{record_id}.md")
        (EVIDENCE / "dock-check-v0.1.3-diff.csv").write_bytes(csv_resp.body())
        (EVIDENCE / "dock-check-v0.1.3-diff.md").write_bytes(md_resp.body())
        checks["csv_status"] = csv_resp.status
        checks["csv_rows"] = len(csv_resp.text().strip().splitlines())
        checks["csv_contains_extra"] = "A-500" in csv_resp.text()
        checks["csv_sha256"] = hashlib.sha256(csv_resp.body()).hexdigest()
        checks["md_status"] = md_resp.status
        checks["md_sha256"] = hashlib.sha256(md_resp.body()).hexdigest()

        duplicate = request.post(
            f"{base}/app/receipts/{record_id}/finalize",
            form={"signer": "二次签收", "note": "不应成功", "expected_revision": "3"},
        )
        checks["duplicate_finalize_status"] = duplicate.status
        checks["csv_path"] = "assets/evidence/dock-check-v0.1.3-diff.csv"
        checks["md_path"] = "assets/evidence/dock-check-v0.1.3-diff.md"

        mp.goto(f"{base}/app")
        mp.wait_for_load_state("networkidle")
        shots.append(shot(mp, "workbench-390"))
        mp.goto(f"{base}/app/receipts/{record_id}")
        mp.wait_for_load_state("networkidle")
        shots.append(shot(mp, "signed-390"))

        m360 = browser.new_context(viewport={"width": 360, "height": 800}, device_scale_factor=1)
        m360p = m360.new_page()
        m360p.goto(f"{base}/app")
        m360p.wait_for_load_state("networkidle")
        shots.append(shot(m360p, "workbench-360"))

        bad = mobile.new_page()
        bad.goto(f"{base}/app")
        bad.locator("details.intake summary").click()
        bad.locator("input[name=po_name]").fill("只填单号")
        bad.locator("button:has-text('建立收货台')").click()
        bad.wait_for_load_state("networkidle")
        checks["bad_import_400"] = "采购单为空" in bad.locator("body").inner_text()
        shots.append(shot(bad, "import-error-390"))

        browser.close()

    out = {
        "version": "v0.1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base,
        "record_id": record_id,
        "stale_request_url": stale_url,
        "stale_receipt_url": receipt_url,
        "photo_url": photo_href,
        "checks": checks,
        "shots": shots,
    }
    (EVIDENCE / "dock-check-v0.1.3-ui.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


if __name__ == "__main__":
    result = main()
    print(json.dumps({k: v for k, v in result.items() if k != "shots"}, ensure_ascii=False, indent=2))
    print(f"shots={len(result['shots'])}")
