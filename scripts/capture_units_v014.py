"""Capture Dock Check v0.1.4 unit-summary evidence against a running server.

Run with a Playwright-capable interpreter, e.g. the restore-check venv:
    python scripts/capture_units_v014.py --base-url http://127.0.0.1:8781
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "assets" / "shots"
EVIDENCE = ROOT / "assets" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shot(page, name: str, full_page: bool = True) -> dict:
    path = SHOTS / f"dock-check-v0.1.4-{name}.png"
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
          body: document.body.scrollWidth,
          unitWrap: document.querySelector('.unit-table-wrap')?.clientWidth || 0,
          unitTable: document.querySelector('.unit-table')?.scrollWidth || 0
        })"""
    )


def main() -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8781")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    SHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    checks: dict = {}
    shots: list[dict] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True)
        desktop = browser.new_context(viewport={"width": 1280, "height": 900})
        page = desktop.new_page()
        page.goto(f"{base}/app")
        page.wait_for_load_state("networkidle")
        checks["workbench_has_unit_chips"] = page.locator(".unit-chip").count() == 5
        checks["workbench_has_no_flat_total"] = "采购 157" not in page.locator("body").inner_text()
        shots.append(shot(page, "workbench-1280"))

        page.locator("button:has-text('用这张样例开始收货')").click()
        page.wait_for_url("**/app/receipts/**")
        page.wait_for_load_state("networkidle")
        receipt_url = page.url
        record_id = receipt_url.rsplit("/", 1)[-1]
        checks["receipt_has_unit_summary"] = "不同单位不合并" in page.locator("body").inner_text()
        checks["receipt_unit_rows"] = page.locator(".unit-table tbody tr").count()
        checks["receipt_has_five_units"] = all(
            unit in page.locator(".unit-table").inner_text() for unit in ["包", "瓶", "箱", "只", "卷"]
        )
        checks["receipt_summary_has_grouped_units"] = "包 30/30/30" in page.locator(".receipt-hero").inner_text()
        checks["receipt_no_flat_total"] = "采购 157" not in page.locator("body").inner_text()
        checks["receipt_widths_1280"] = widths(page)
        shots.append(shot(page, "receipt-1280"))

        mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        mp = mobile.new_page()
        mp.goto(receipt_url)
        mp.wait_for_load_state("networkidle")
        checks["receipt_widths_390"] = widths(mp)
        checks["mobile_page_not_overflow"] = widths(mp)["doc"] == 390 and widths(mp)["body"] == 390
        checks["mobile_unit_cards_visible"] = mp.locator(".unit-table tbody tr").count() == 5
        checks["mobile_unit_fields_visible"] = all(
            mp.locator(f".unit-table td[data-label='{label}']").count() == 5
            for label in ["实收", "破损", "可用", "差异"]
        )
        checks["mobile_unit_label_cells"] = mp.locator(".unit-table td[data-label]").count()
        shots.append(shot(mp, "receipt-390"))

        request = desktop.request
        csv_resp = request.get(f"{base}/app/records/{record_id}.csv")
        md_resp = request.get(f"{base}/app/records/{record_id}.md")
        (EVIDENCE / "dock-check-v0.1.4-diff.csv").write_bytes(csv_resp.body())
        (EVIDENCE / "dock-check-v0.1.4-diff.md").write_bytes(md_resp.body())
        reader = csv.DictReader(io.StringIO(csv_resp.text()))
        rows = list(reader)
        checks["csv_status"] = csv_resp.status
        checks["csv_header"] = csv_resp.text().splitlines()[0]
        checks["csv_has_unit_column"] = "unit" in (reader.fieldnames or [])
        checks["csv_all_rows_have_unit"] = all(row.get("unit") for row in rows)
        checks["csv_units"] = {row["sku"]: row["unit"] for row in rows}
        checks["csv_extra_a500_is_box"] = checks["csv_units"].get("A-500") == "箱"
        checks["csv_sha256"] = hashlib.sha256(csv_resp.body()).hexdigest()
        checks["md_status"] = md_resp.status
        checks["md_sha256"] = hashlib.sha256(md_resp.body()).hexdigest()
        checks["unit_table_text"] = mp.locator(".unit-table").inner_text()
        checks["record_id"] = record_id
        checks["receipt_url"] = receipt_url
        checks["csv_path"] = "assets/evidence/dock-check-v0.1.4-diff.csv"
        checks["md_path"] = "assets/evidence/dock-check-v0.1.4-diff.md"

        finalize = page.locator("form[action$='/finalize']")
        finalize.locator("input[name=signer]").fill("收货员 罗之之")
        finalize.locator("input[name=note]").fill("单位分组已核对，差异已拍照")
        with page.expect_navigation():
            page.locator("button:has-text('确认签收并锁定')").click()
        page.wait_for_load_state("networkidle")
        checks["signed"] = page.locator(".signed-block").count() == 1
        checks["signed_signer"] = "收货员 罗之之" in page.locator(".signed-block").inner_text()
        shots.append(shot(page, "signed-1280"))

        printer = desktop.new_page()
        printer.goto(f"{base}/app/receipts/{record_id}/print")
        printer.wait_for_load_state("networkidle")
        print_text = printer.locator(".print-table").inner_text()
        checks["print_has_units"] = "2 箱" in print_text and "2 瓶" in print_text and "2 只" not in print_text
        checks["print_has_signature"] = "收货员 罗之之" in printer.locator(".print-sign").inner_text()
        shots.append(shot(printer, "print-1280"))

        browser.close()

    out = {
        "version": "v0.1.4",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base,
        "checks": checks,
        "shots": shots,
    }
    (EVIDENCE / "dock-check-v0.1.4-units.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


if __name__ == "__main__":
    result = main()
    print(json.dumps({k: v for k, v in result.items() if k != "shots"}, ensure_ascii=False, indent=2))
    print(f"shots={len(result['shots'])}")
