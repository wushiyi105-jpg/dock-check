"""Dock Check 页面事实：标题、字段和样例。"""
PRODUCT = {
    "repo": "dock-check",
    "package": "dock_check",
    "name": "Dock Check",
  "scope": "local",
    "kicker": "采购收货",
    "headline": "货到了，先别签收，先把差异摆出来",
    "deck": "给门店或小仓的收货员：把采购单和送货单并排对齐，按箱规换算，现场记破损，签收前导出一张差异单。",
    "action": "生成到货差异单",
    "steps": ["贴采购单", "贴送货单并标破损", "核对差异并导出"],
    "sample": {
        "order": """sku,品名,数量,单位,箱规
A-100,抽纸 3 层,24,包,24
A-200,洗手液 500ml,12,瓶,6
A-300,垃圾袋 50L,4,箱,1
A-400,一次性手套 M,10,盒,10""",
        "delivery": """sku,品名,数量,单位,破损
A-100,抽纸 3 层,1,箱,0
A-200,洗手液 500ml,10,瓶,0
A-300,垃圾袋 50L,3,箱,0
A-500,厨房纸,2,箱,0""",
        "damage": "A-200,2",
    },
    "fields": [
        {"name": "order", "label": "采购单 CSV", "rows": 6, "placeholder": "sku,品名,数量,单位,箱规"},
        {"name": "delivery", "label": "送货单 CSV", "rows": 6, "placeholder": "sku,品名,数量,单位,破损"},
        {"name": "damage", "label": "破损登记（SKU,数量）", "rows": 2, "placeholder": "A-200,2"},
    ],
    "theme": {
        "bg": "#eef0ea", "surface": "#fffdf7", "ink": "#1c2a24", "muted": "#68746c",
        "line": "#d5d8ce", "accent": "#c2612f", "accent2": "#2f5d4e",
        "font": '"IBM Plex Sans","PingFang SC","Microsoft YaHei",sans-serif',
        "serif": '"Georgia","Songti SC",serif', "radius": "2px",
    },
}
