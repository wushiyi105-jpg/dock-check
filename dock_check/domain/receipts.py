"""Dock Check：采购单、两次送货、现场实收和签收差异单。"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

BOX_UNITS = {"箱", "件", "盒"}
STATUS_ORDER = {"待登记": 0, "未到货": 1, "破损": 2, "短少": 3, "多送": 4, "未订购": 5, "一致": 6}


class DomainError(ValueError):
    """用户可纠正的业务错误。"""


SEED_ORDER = """sku,品名,数量,单位,箱规
A-100,抽纸 3 层,24,包,24
A-200,洗手液 500ml,12,瓶,6
A-300,垃圾袋 50L,4,箱,1
A-400,一次性手套 M,100,只,10
A-600,咖啡杯 8oz,6,包,1
A-700,洗洁精 1L,8,瓶,1
A-800,保鲜膜 30cm,3,卷,1"""

SEED_DELIVERY_1 = """sku,品名,数量,单位,破损,备注
A-100,抽纸 3 层,1,箱,0,整箱到货
A-200,洗手液 500ml,10,瓶,0,外箱挤压
A-300,垃圾袋 50L,3,箱,0,短一箱
A-400,一次性手套 M,8,盒,0,第一批
A-500,厨房纸,2,箱,0,采购单没有这一行
A-600,咖啡杯 8oz,4,包,0,第一批
A-700,洗洁精 1L,6,瓶,0,少两瓶
A-800,保鲜膜 30cm,3,卷,0,外箱完好"""

SEED_DELIVERY_2 = """sku,品名,数量,单位,破损,备注
A-200,洗手液 500ml,2,瓶,0,补送
A-400,一次性手套 M,2,盒,0,补齐
A-600,咖啡杯 8oz,2,包,0,补齐"""

SEED_DAMAGE = "A-200,2"
SEED_ACTUALS = """A-100,24
A-200,12
A-300,3
A-400,100
A-500,2
A-600,6
A-700,6
A-800,3"""

SEED_FIELDS = {
    "po_name": "PO-2026-1130 门店补货",
    "order": SEED_ORDER,
    "delivery1_name": "送货单 1 · 大车",
    "delivery1": SEED_DELIVERY_1,
    "delivery2_name": "送货单 2 · 补送",
    "delivery2": SEED_DELIVERY_2,
    "damage": SEED_DAMAGE,
    "actuals": SEED_ACTUALS,
}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _dec(value: Any, field: str, *, allow_zero: bool = True) -> Decimal:
    raw = _text(value)
    if not raw:
        raise DomainError(f"{field}不能为空")
    try:
        number = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise DomainError(f"{field} 不是有效数字：{raw!r}") from None
    if not allow_zero and number <= 0:
        raise DomainError(f"{field} 必须大于 0")
    if number < 0:
        raise DomainError(f"{field} 不能为负数")
    return number


def _whole(value: Any, field: str) -> int:
    number = _dec(value, field)
    if number != number.to_integral_value():
        raise DomainError(f"{field} 必须是整数基本单位")
    return int(number)


def _rows(text: str, required: tuple[str, ...], label: str) -> list[dict[str, str]]:
    raw = _text(text)
    if not raw:
        raise DomainError(f"{label}为空")
    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames:
        raise DomainError(f"{label}缺少表头")
    names = [name.strip() for name in reader.fieldnames]
    missing = [name for name in required if name not in names]
    if missing:
        raise DomainError(f"{label}缺少列：{', '.join(missing)}")
    out: list[dict[str, str]] = []
    for index, row in enumerate(reader, start=2):
        clean = {str(k or "").strip(): _text(v) for k, v in row.items()}
        if not any(clean.values()):
            continue
        if not clean.get("sku"):
            raise DomainError(f"{label} 第 {index} 行缺少 SKU")
        out.append(clean)
    if not out:
        raise DomainError(f"{label}没有有效数据行")
    return out


def to_base(qty: Decimal, unit: str, pack_size: Decimal) -> Decimal:
    """送货单位是箱/件/盒时，按采购行箱规换算到基本单位。"""
    unit = unit.strip()
    if unit in BOX_UNITS:
        if pack_size <= 0:
            raise DomainError(f"单位 {unit} 的箱规必须大于 0")
        return qty * pack_size
    return qty


def _parse_map(text: str, label: str) -> dict[str, Decimal]:
    """解析 SKU,数量；分号或换行分隔。"""
    out: dict[str, Decimal] = {}
    raw = _text(text)
    if not raw:
        return out
    for part in raw.replace("\n", ";").split(";"):
        if not part.strip():
            continue
        if "," not in part:
            raise DomainError(f"{label}应为 SKU,数量：{part!r}")
        sku, value = [piece.strip() for piece in part.split(",", 1)]
        if not sku:
            raise DomainError(f"{label}缺少 SKU")
        out[sku] = out.get(sku, Decimal(0)) + _dec(value, label)
    return out


def _parse_order(text: str) -> list[dict[str, Any]]:
    rows = _rows(text, ("sku", "品名", "数量", "单位"), "采购单")
    order: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        sku = row["sku"]
        if sku in seen:
            raise DomainError(f"采购单 SKU 重复：{sku}")
        seen.add(sku)
        pack = _dec(row.get("箱规") or 1, "箱规", allow_zero=False)
        qty = _dec(row["数量"], "采购数量")
        order.append({
            "sku": sku,
            "name": row["品名"],
            "unit": row["单位"],
            "pack": pack,
            "ordered": _whole(qty, "采购数量"),
        })
    return order


def _parse_delivery(text: str, label: str) -> list[dict[str, Any]]:
    rows = _rows(text, ("sku", "品名", "数量", "单位"), label)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        sku = row["sku"]
        if sku in seen:
            raise DomainError(f"{label} SKU 重复：{sku}")
        seen.add(sku)
        out.append({
            "sku": sku,
            "name": row["品名"],
            "unit": row["单位"],
            "qty": _dec(row["数量"], "送货数量"),
            "damage": _dec(row.get("破损") or 0, "破损数量") if row.get("破损") else Decimal(0),
            "note": row.get("备注", ""),
        })
    return out


def _status(line: dict[str, Any]) -> str:
    if not line["counted"]:
        return "待登记"
    if line["ordered"] == 0:
        return "未订购"
    if line["damaged"] > 0:
        return "破损"
    if line["actual"] == 0 and line["delivered"] == 0:
        return "未到货"
    if line.get("diff", 0) < 0:
        return "短少"
    if line.get("diff", 0) > 0:
        return "多送"
    return "一致"


def _unit_totals(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按单位分组汇总；不同单位绝不加成一个总数。"""
    buckets: dict[str, dict[str, Any]] = {}
    for line in lines:
        unit = str(line["unit"])
        bucket = buckets.setdefault(unit, {
            "unit": unit, "lines": 0, "pending": 0, "ordered": 0, "delivered": 0,
            "actual": 0, "damaged": 0, "usable": 0, "diff": 0, "first_line": int(line["line_no"]),
        })
        bucket["lines"] += 1
        bucket["pending"] += 0 if line["counted"] else 1
        bucket["ordered"] += int(line["ordered"])
        bucket["delivered"] += int(line["delivered"])
        bucket["actual"] += int(line["actual"] or 0)
        bucket["damaged"] += int(line["damaged"])
        bucket["usable"] += int(line["usable"])
        bucket["diff"] += int(line["diff"])
        bucket["first_line"] = min(bucket["first_line"], int(line["line_no"]))
    return sorted(buckets.values(), key=lambda item: (item["first_line"], item["unit"]))


def _unit_summary(unit_totals: list[dict[str, Any]]) -> str:
    parts = []
    for item in unit_totals:
        part = f"{item['unit']} {item['ordered']}/{item['actual']}/{item['usable']}"
        if item["damaged"]:
            part += f"（破损 {item['damaged']}）"
        if item["pending"]:
            part += f"（待登记 {item['pending']} 行）"
        parts.append(part)
    return "；".join(parts)


def _line_rows(lines: list[dict[str, Any]]) -> list[list[Any]]:
    columns = ["行号", "SKU", "品名", "单位", "采购", "送货", "实收", "破损", "可用", "差异", "状态"]
    rows = []
    for line in lines:
        actual = "" if line["actual"] is None else line["actual"]
        rows.append([
            line["line_no"], line["sku"], line["name"], line["unit"], line["ordered"], line["delivered"],
            actual, line["damaged"], line["usable"], line["diff"], line["status"],
        ])
    return [columns, rows]  # type: ignore[list-item]


def _csv_artifact(lines: list[dict[str, Any]], po_name: str) -> dict[str, str]:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=[
        "line_no", "sku", "name", "unit", "ordered", "delivered", "actual", "damaged", "usable", "diff",
        "status", "note", "photo",
    ])
    writer.writeheader()
    for line in lines:
        writer.writerow({
            "line_no": line["line_no"], "sku": line["sku"], "name": line["name"], "unit": line["unit"],
            "ordered": line["ordered"], "delivered": line["delivered"],
            "actual": "" if line["actual"] is None else line["actual"],
            "damaged": line["damaged"], "usable": line["usable"], "diff": line["diff"],
            "status": line["status"], "note": line.get("note", ""), "photo": line.get("photo", ""),
        })
    return {"name": f"{po_name.replace(' ', '-')}-差异单.csv", "content": out.getvalue()}


def _refresh(result: dict[str, Any]) -> dict[str, Any]:
    lines = result["lines"]
    for line in lines:
        if line["actual"] is not None:
            line["usable"] = max(0, int(line["actual"]) - int(line["damaged"]))
            line["diff"] = line["usable"] - int(line["ordered"])
        else:
            line["usable"] = 0
            line["diff"] = 0
        line["status"] = _status(line)

    bad = [line for line in lines if line["status"] != "一致"]
    pending = [line for line in lines if not line["counted"]]
    unit_totals = _unit_totals(lines)
    state = result.get("state", "open")
    label = "已签收" if state == "signed" else "待签收"
    result.update({
        "status": "partial" if bad else "ok",
        "state": state,
        "title": f"{result['po_name']} · 到货差异单",
        "summary": (
            f"{len(lines)} 行，{len(bad)} 行异常，{len(pending)} 行待登记；"
            f"按单位 采购/实收/可用：{_unit_summary(unit_totals)}。"
        ),
        "metrics": [
            {"label": "到货行", "value": str(len(lines)), "tone": "normal"},
            {"label": "异常行", "value": str(len(bad)), "tone": "bad" if bad else "good"},
            {"label": "待登记", "value": str(len(pending)), "tone": "bad" if pending else "good"},
        ],
        "unit_totals": unit_totals,
        "sections": [
            {"heading": "异常行", "type": "table", "columns": _line_rows(bad)[0], "rows": _line_rows(bad)[1]},
            {"heading": "正常行", "type": "table", "columns": _line_rows([x for x in lines if x["status"] == "一致"])[0],
             "rows": _line_rows([x for x in lines if x["status"] == "一致"])[1]},
        ],
        "artifact": _csv_artifact(lines, result["po_name"]),
        "raw": {
            "lines": lines,
            "unit_totals": unit_totals,
            "anomaly_count": len(bad),
            "pending_count": len(pending),
            "state_label": label,
        },
    })
    return result


def build_session(fields: dict[str, Any], revision: int = 1) -> dict[str, Any]:
    """从采购单和最多两张送货单建立待收货工作台。"""
    order = _parse_order(_text(fields.get("order")))
    delivery1 = _parse_delivery(_text(fields.get("delivery1")), _text(fields.get("delivery1_name")) or "送货单 1")
    delivery2 = (
        _parse_delivery(_text(fields.get("delivery2")), _text(fields.get("delivery2_name")) or "送货单 2")
        if _text(fields.get("delivery2")) else []
    )
    deliveries: list[dict[str, Any]] = [
        {"name": _text(fields.get("delivery1_name")) or "送货单 1", "rows": delivery1},
        *([{"name": _text(fields.get("delivery2_name")) or "送货单 2", "rows": delivery2}] if delivery2 else []),
    ]
    damage_map = _parse_map(_text(fields.get("damage")), "破损登记")
    actual_map = _parse_map(_text(fields.get("actuals")), "现场实收")
    for delivery in deliveries:
        for row in delivery["rows"]:
            damage_map[row["sku"]] = damage_map.get(row["sku"], Decimal(0)) + row["damage"]

    order_map = {line["sku"]: line for line in order}
    delivered: dict[str, int] = {}
    delivery_units: dict[str, set[str]] = {}
    notes: dict[str, list[str]] = {}
    for delivery in deliveries:
        for row in delivery["rows"]:
            pack = order_map.get(row["sku"], {}).get("pack", Decimal(1))
            value = to_base(row["qty"], row["unit"], pack)
            delivered[row["sku"]] = delivered.get(row["sku"], 0) + _whole(value, f"{delivery['name']} {row['sku']} 数量")
            delivery_units.setdefault(row["sku"], set()).add(row["unit"])
            if row.get("note"):
                notes.setdefault(row["sku"], []).append(row["note"])

    lines: list[dict[str, Any]] = []
    for index, item in enumerate(order, start=1):
        sku = item["sku"]
        actual = actual_map.get(sku)
        damage = int(damage_map.get(sku, Decimal(0)))
        lines.append({
            "line_no": index, "sku": sku, "name": item["name"], "unit": item["unit"],
            "pack": int(item["pack"]), "ordered": item["ordered"],
            "delivered": delivered.get(sku, 0), "actual": int(actual) if actual is not None else None,
            "damaged": damage, "counted": actual is not None, "note": "；".join(notes.get(sku, [])),
            "photo": "",
        })
    for offset, sku in enumerate((sku for sku in delivered if sku not in order_map), start=len(order) + 1):
        actual = actual_map.get(sku)
        units = delivery_units.get(sku, set())
        if len(units) > 1:
            raise DomainError(f"未订购 SKU {sku} 出现多个单位：{', '.join(sorted(units))}，无法按同一单位汇总")
        unit = next(iter(units), "件")
        lines.append({
            "line_no": offset, "sku": sku, "name": next(
                row["name"] for delivery in deliveries for row in delivery["rows"] if row["sku"] == sku
            ), "unit": unit, "pack": 1, "ordered": 0, "delivered": delivered[sku],
            "actual": int(actual) if actual is not None else None,
            "damaged": int(damage_map.get(sku, Decimal(0))), "counted": actual is not None,
            "note": "；".join(notes.get(sku, [])), "photo": "",
        })
    result: dict[str, Any] = {
        "mode": "receipt",
        "po_name": _text(fields.get("po_name")) or "今日收货",
        "line_count": len(lines),
        "delivery_count": len(deliveries),
        "state": "open",
        "revision": revision,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "fields": {k: _text(v) for k, v in fields.items()},
        "lines": sorted(lines, key=lambda x: (STATUS_ORDER.get(_status(x), 99), x["line_no"])),
    }
    return _refresh(result)


def apply_count(result: dict[str, Any], line_no: int, actual: Any, damaged: Any, note: str = "", photo: str = "") -> dict[str, Any]:
    if result.get("state") == "signed":
        raise DomainError("已签收，不能再改；如需复验请另开一张收货单")
    line = next((item for item in result["lines"] if int(item["line_no"]) == int(line_no)), None)
    if line is None:
        raise DomainError(f"找不到行号 {line_no}")
    line["actual"] = _whole(actual, "现场实收")
    line["damaged"] = _whole(damaged or 0, "破损数量")
    if line["damaged"] > line["actual"]:
        raise DomainError("破损数量不能大于实收数量")
    line["note"] = _text(note)[:200]
    if photo:
        line["photo"] = photo
    line["counted"] = True
    result["revision"] = int(result.get("revision", 1)) + 1
    return _refresh(result)


def finalize(result: dict[str, Any], signer: str, note: str = "") -> dict[str, Any]:
    if result.get("state") == "signed":
        return result
    pending = [line for line in result["lines"] if not line["counted"]]
    if pending:
        raise DomainError(f"还有 {len(pending)} 行没有登记实收：{', '.join(str(x['line_no']) for x in pending)}")
    if not _text(signer):
        raise DomainError("签收人不能为空")
    result["state"] = "signed"
    result["signature"] = {
        "signer": _text(signer), "note": _text(note)[:200],
        "signed_at": datetime.now(timezone.utc).isoformat(),
    }
    result["revision"] = int(result.get("revision", 1)) + 1
    return _refresh(result)
