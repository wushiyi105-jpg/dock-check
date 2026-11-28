"""采购收货对账：纯规则、可解释、可复算。"""
from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation
from typing import Any

SAMPLE_ORDER = """sku,品名,数量,单位,箱规
A-100,抽纸 3 层,24,包,24
A-200,洗手液 500ml,12,瓶,6
A-300,垃圾袋 50L,4,箱,1
A-400,一次性手套 M,10,盒,10"""
SAMPLE_DELIVERY = """sku,品名,数量,单位,破损
A-100,抽纸 3 层,1,箱,0
A-200,洗手液 500ml,10,瓶,0
A-300,垃圾袋 50L,3,箱,0
A-500,厨房纸,2,箱,0"""
SAMPLE_DAMAGE = "A-200,2"


class DomainError(ValueError):
    """用户可纠正的业务错误。"""


def _dec(value: Any, field: str) -> Decimal:
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise DomainError(f"{field} 不是有效数字：{value!r}") from None
    if number < 0:
        raise DomainError(f"{field} 不能为负数")
    return number


def _rows(text: str, required: tuple[str, ...], label: str) -> list[dict[str, str]]:
    text = text.strip()
    if not text:
        raise DomainError(f"{label}为空")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise DomainError(f"{label}缺少表头")
    missing = [name for name in required if name not in reader.fieldnames]
    if missing:
        raise DomainError(f"{label}缺少列：{', '.join(missing)}")
    return [{(k or '').strip(): (v or '').strip() for k, v in row.items()} for row in reader]


def to_base(qty: Decimal, unit: str, pack_size: Decimal) -> Decimal:
    unit = unit.strip()
    if unit in {"箱", "件", "盒"} and pack_size > 0:
        return qty * pack_size
    return qty


def run(fields: dict[str, Any]) -> dict[str, Any]:
    order_rows = _rows(str(fields.get("order", "")), ("sku", "品名", "数量", "单位"), "采购单")
    delivery_rows = _rows(str(fields.get("delivery", "")), ("sku", "品名", "数量", "单位"), "送货单")

    order: dict[str, dict[str, Any]] = {}
    for row in order_rows:
        sku = row["sku"]
        if sku in order:
            raise DomainError(f"采购单 SKU 重复：{sku}")
        pack = _dec(row.get("箱规") or 1, "箱规")
        qty = _dec(row["数量"], "采购数量")
        order[sku] = {
            "sku": sku, "name": row["品名"], "unit": row["单位"],
            "pack": pack, "ordered_base": to_base(qty, row["单位"], pack),
        }

    deliveries: dict[str, dict[str, Any]] = {}
    for row in delivery_rows:
        sku = row["sku"]
        if sku in deliveries:
            raise DomainError(f"送货单 SKU 重复：{sku}")
        source_pack = order.get(sku, {}).get("pack", Decimal(1))
        qty = _dec(row["数量"], "送货数量")
        deliveries[sku] = {
            "sku": sku, "name": row["品名"], "unit": row["单位"],
            "received_base": to_base(qty, row["单位"], source_pack),
            "damaged_base": Decimal(0), "note": row.get("破损", ""),
        }

    damage_text = str(fields.get("damage", "")).strip()
    if damage_text:
        for raw in damage_text.replace("\n", ";").split(";"):
            if not raw.strip():
                continue
            if "," not in raw:
                raise DomainError(f"破损登记应为 SKU,数量：{raw!r}")
            sku, qty_text = [part.strip() for part in raw.split(",", 1)]
            if sku not in deliveries:
                raise DomainError(f"破损 SKU 不在送货单：{sku}")
            deliveries[sku]["damaged_base"] += _dec(qty_text, "破损数量")

    rows: list[dict[str, Any]] = []
    for sku, item in order.items():
        got = deliveries.get(sku)
        received = got["received_base"] if got else Decimal(0)
        damaged = got["damaged_base"] if got else Decimal(0)
        usable = received - damaged
        diff = usable - item["ordered_base"]
        if not got:
            status = "未到货"
        elif diff < 0:
            status = "短少"
        elif diff > 0:
            status = "多送"
        else:
            status = "一致"
        if damaged > 0:
            status = "破损"
        rows.append({
            "sku": sku, "name": item["name"], "ordered": int(item["ordered_base"]),
            "received": int(received), "damaged": int(damaged),
            "usable": int(usable), "diff": int(diff), "status": status,
            "source": got["note"] if got else "",
        })

    for sku, got in deliveries.items():
        if sku not in order:
            rows.append({
                "sku": sku, "name": got["name"], "ordered": 0,
                "received": int(got["received_base"]), "damaged": int(got["damaged_base"]),
                "usable": int(got["received_base"] - got["damaged_base"]),
                "diff": int(got["received_base"] - got["damaged_base"]),
                "status": "未订购", "source": got["note"],
            })

    bad = [row for row in rows if row["status"] != "一致"]
    total_ordered = sum((item["ordered_base"] for item in order.values()), Decimal(0))
    total_usable = sum((Decimal(row["usable"]) for row in rows), Decimal(0))
    status = "partial" if bad else "ok"

    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=["sku", "name", "ordered", "received", "damaged", "usable", "diff", "status", "source"])
    writer.writeheader()
    writer.writerows(rows)

    return {
        "status": status,
        "title": f"到货差异单 · {len(rows)} 行",
        "summary": f"{len(bad)} 行需要处理；采购 {int(total_ordered)}，可用 {int(total_usable)}。",
        "metrics": [
            {"label": "采购总量", "value": f"{int(total_ordered)}", "tone": "normal"},
            {"label": "可用实收", "value": f"{int(total_usable)}", "tone": "normal"},
            {"label": "异常行", "value": f"{len(bad)}", "tone": "bad" if bad else "good"},
        ],
        "sections": [
            {"heading": "逐 SKU 对账", "type": "table",
             "columns": ["SKU", "品名", "采购", "实收", "破损", "可用", "差异", "状态"],
             "rows": [[r["sku"], r["name"], r["ordered"], r["received"], r["damaged"], r["usable"], r["diff"], r["status"]] for r in rows]},
            {"heading": "异常处理", "type": "list",
             "items": [f"{r['sku']} {r['name']}：{r['status']}，差异 {r['diff']:+d}{('，' + r['source']) if r['source'] else ''}" for r in bad] or ["没有异常行。"]},
        ],
        "artifact": {"name": "到货差异单.csv", "content": out.getvalue()},
        "raw": {"rows": rows},
    }


def assistant_proposal(text: str) -> dict[str, Any]:
    """从粘贴文本拆出两份 CSV 的候选；只做规则解析，字段仍需用户确认。"""
    text = text.strip()
    parts = text.split("---")
    if len(parts) >= 2:
        return {"fields": {"order": parts[0].strip(), "delivery": parts[1].strip()},
                "notes": ["已按 --- 拆成采购单与送货单；请核对表头和数量。"]}
    return {"fields": {"order": text}, "notes": ["只识别到一份表；送货单仍需粘贴或上传。"]}
