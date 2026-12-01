"""Dock Check 页面事实：标题、字段和样例。"""
from typing import Any

from dock_check.domain.receipts import SEED_FIELDS

PRODUCT: dict[str, Any] = {
    "repo": "dock-check",
    "package": "dock_check",
    "name": "Dock Check",
    "scope": "local",
    "kicker": "采购收货",
    "headline": "货到了，先别签收，先把差异摆出来",
    "deck": "给门店或小仓的收货员：把采购单、两张送货单和现场实收放到同一张收货台上，按箱规换算，异常行置顶，签收前导出差异单。",
    "action": "开始收货",
    "steps": ["导入采购单", "核对两次送货", "登记实收并签收"],
    "sample": SEED_FIELDS,
    "fields": [
        {"name": "po_name", "label": "采购单名称", "rows": 1, "placeholder": "PO-2026-1130 门店补货"},
        {"name": "order", "label": "采购单 CSV", "rows": 6, "placeholder": "sku,品名,数量,单位,箱规"},
        {"name": "delivery1_name", "label": "第一张送货单名称", "rows": 1, "placeholder": "送货单 1 · 大车"},
        {"name": "delivery1", "label": "第一张送货单 CSV", "rows": 6, "placeholder": "sku,品名,数量,单位,破损,备注"},
        {"name": "delivery2_name", "label": "补送单名称（可空）", "rows": 1, "placeholder": "送货单 2 · 补送"},
        {"name": "delivery2", "label": "补送单 CSV（可空）", "rows": 4, "placeholder": "sku,品名,数量,单位,破损,备注"},
        {"name": "damage", "label": "破损登记（SKU,数量；分号分隔）", "rows": 2, "placeholder": "A-200,2"},
        {"name": "actuals", "label": "现场实收（SKU,数量；可空，逐行登记）", "rows": 4, "placeholder": "A-100,24; A-200,12"},
    ],
    "theme": {
        "bg": "#eef0ea", "surface": "#fffdf7", "ink": "#1c2a24", "muted": "#68746c",
        "line": "#d5d8ce", "accent": "#c2612f", "accent2": "#2f5d4e",
        "font": '"IBM Plex Sans","PingFang SC","Microsoft YaHei",sans-serif',
        "serif": '"Georgia","Songti SC",serif', "radius": "2px",
    },
}

