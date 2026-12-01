import base64
import csv
import io
import re

import pytest
from fastapi.testclient import TestClient

from dock_check.adapters.db import store
from dock_check.domain.receipts import (
    SEED_FIELDS,
    DomainError,
    apply_count,
    build_session,
    finalize,
)
from dock_check.iface.web import app

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_seed_session_has_two_deliveries_damage_short_and_extra():
    result = build_session(SEED_FIELDS)
    lines = {line["sku"]: line for line in result["lines"]}
    assert result["line_count"] == 8
    assert result["delivery_count"] == 2
    assert result["state"] == "open"
    assert lines["A-100"]["delivered"] == 24
    assert lines["A-400"]["delivered"] == 100
    assert lines["A-600"]["delivered"] == 6
    assert lines["A-200"]["status"] == "破损"
    assert lines["A-200"]["usable"] == 10
    assert lines["A-300"]["status"] == "短少"
    assert lines["A-500"]["status"] == "未订购"
    assert lines["A-700"]["status"] == "短少"
    assert result["metrics"][1]["value"] == "4"


def test_seed_totals_are_grouped_by_unit_not_added_together():
    result = build_session(SEED_FIELDS)
    units = {item["unit"]: item for item in result["unit_totals"]}
    assert [item["unit"] for item in result["unit_totals"]] == ["包", "瓶", "箱", "只", "卷"]
    assert (units["包"]["ordered"], units["包"]["actual"], units["包"]["usable"]) == (30, 30, 30)
    assert (units["瓶"]["ordered"], units["瓶"]["actual"], units["瓶"]["usable"]) == (20, 18, 16)
    assert units["瓶"]["damaged"] == 2
    assert (units["箱"]["ordered"], units["箱"]["actual"], units["箱"]["usable"]) == (4, 5, 5)
    assert "按单位 采购/实收/可用" in result["summary"]
    assert "采购 157" not in result["summary"]
    lines = {line["sku"]: line for line in result["lines"]}
    assert lines["A-500"]["unit"] == "箱"


def test_csv_has_unit_column_for_every_row():
    result = build_session(SEED_FIELDS)
    reader = csv.DictReader(io.StringIO(result["artifact"]["content"]))
    assert "unit" in (reader.fieldnames or [])
    rows = {row["sku"]: row for row in reader}
    assert rows["A-300"]["unit"] == "箱"
    assert rows["A-200"]["unit"] == "瓶"
    assert rows["A-500"]["unit"] == "箱"


def test_extra_sku_with_two_units_is_rejected():
    fields = {
        "po_name": "混合单位额外行",
        "order": "sku,品名,数量,单位,箱规\nA-100,抽纸,24,包,24",
        "delivery1": "sku,品名,数量,单位\nX-1,厨房纸,1,箱",
        "delivery2": "sku,品名,数量,单位\nX-1,厨房纸,2,包",
    }
    with pytest.raises(DomainError, match="多个单位"):
        build_session(fields)


def test_count_and_finalize_increment_revision_and_lock():
    result = build_session(SEED_FIELDS)
    result = apply_count(result, 1, "23", "0", "少一包")
    assert result["revision"] == 2
    assert {line["line_no"]: line for line in result["lines"]}[1]["status"] == "短少"
    result = finalize(result, "收货员 罗之之", "差异已拍照")
    assert result["state"] == "signed"
    assert result["signature"]["signer"] == "收货员 罗之之"
    assert result["revision"] == 3
    signed = finalize(result, "另一个人", "")
    assert signed["revision"] == 3
    assert signed["signature"]["signer"] == "收货员 罗之之"


def test_finalize_blocks_on_unregistered_lines():
    fields = dict(SEED_FIELDS)
    fields["actuals"] = ""
    result = build_session(fields)
    assert result["metrics"][2]["value"] == "8"
    with pytest.raises(DomainError, match="没有登记实收"):
        finalize(result, "收货员")


def test_bad_delivery_and_duplicate_sku_are_rejected():
    fields = dict(SEED_FIELDS)
    fields["delivery1"] = "sku,品名,数量,单位\nA-100,抽纸,1,包\nA-100,抽纸,2,包"
    with pytest.raises(DomainError, match="重复"):
        build_session(fields)
    fields["order"] = "sku,品名,数量,单位,箱规\nA-100,抽纸,1,包,0"
    with pytest.raises(DomainError, match="箱规"):
        build_session(fields)


def test_sample_web_flow_count_photo_conflict_and_sign():
    client = TestClient(app)
    response = client.post("/app/sample", follow_redirects=False)
    assert response.status_code == 303
    url = response.headers["location"]
    record_id = url.rsplit("/", 1)[-1]
    detail = client.get(url)
    assert detail.status_code == 200
    assert "今日收货" in client.get("/app").text
    assert "A-500" in detail.text
    assert "未订购" in detail.text

    rec = store.get(record_id)
    assert rec and rec["result"]["revision"] == 1
    count = client.post(
        f"/app/receipts/{record_id}/count",
        data={"line_no": "1", "actual": "23", "damaged": "0", "note": "少一包", "expected_revision": "1"},
        files={"photo": ("proof.png", PNG, "image/png")},
        follow_redirects=False,
    )
    assert count.status_code == 303
    rec = store.get(record_id)
    assert rec["result"]["revision"] == 2
    assert f"/media/{record_id}/" in client.get(url).text

    stale = client.post(
        f"/app/receipts/{record_id}/count",
        data={"line_no": "1", "actual": "24", "damaged": "0", "note": "", "expected_revision": "1"},
        follow_redirects=False,
    )
    assert stale.status_code == 409
    assert "刷新后再提交" in stale.text

    photo = re.search(r"/media/[^\"']+\.(png|jpg)", client.get(url).text)
    assert photo
    assert client.get(photo.group(0)).status_code == 200

    signed = client.post(
        f"/app/receipts/{record_id}/finalize",
        data={"signer": "收货员", "note": "短少已拍照", "expected_revision": "2"},
        follow_redirects=False,
    )
    assert signed.status_code == 303
    rec = store.get(record_id)
    assert rec["result"]["state"] == "signed"
    assert rec["result"]["signature"]["signer"] == "收货员"
    assert "已签收" in client.get(f"/app/receipts/{record_id}").text
    assert client.get(f"/app/receipts/{record_id}/print").status_code == 200
    csv_response = client.get(f"/app/records/{record_id}.csv")
    assert csv_response.status_code == 200
    assert "A-500" in csv_response.text
    assert "短少" in csv_response.text


def test_bad_import_returns_400_and_legacy_route_still_works():
    client = TestClient(app)
    bad = client.post("/app/import", data={"po_name": "坏单", "order": "", "delivery1": ""})
    assert bad.status_code == 400
    assert "采购单为空" in bad.text


def test_receipt_page_shows_unit_summary_and_csv_units():
    client = TestClient(app)
    response = client.post("/app/sample", follow_redirects=False)
    assert response.status_code == 303
    detail = client.get(response.headers["location"])
    assert "按单位汇总" in detail.text
    assert "不同单位不合并" in detail.text
    assert "瓶" in detail.text and "箱" in detail.text
    record_id = response.headers["location"].rsplit("/", 1)[-1]
    csv_response = client.get(f"/app/records/{record_id}.csv")
    assert csv_response.status_code == 200
    assert "unit" in csv_response.text.splitlines()[0]
    assert "A-500,厨房纸,箱,0,2,2,0,2,2,未订购" in csv_response.text
