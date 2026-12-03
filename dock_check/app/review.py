"""AI 复核：判断、解释、生成索赔草稿，并用注册工具做有边界的规划。

模型只读应用层给的收据摘要和工具结果；数量、差异、可用数均由
`domain.receipts` 计算。工具不接受任意 SQL、文件路径或未登记动作。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from dock_check.ports.model_client import ModelClient, ModelError

MAX_STEPS = 5
MAX_TEXT = 6000
ALLOWED_TOOLS = {
    "receipt_context": "读取单据摘要、异常计数和按单位汇总；无参数。",
    "discrepancy_lines": "读取异常行；可选参数 statuses（破损/短少/多送/未订购/未到货/待登记）。",
    "line_context": "读取指定行号的计算明细；参数 line_no 为整数。",
    "claim_basis": "按单位汇总已盘点行的破损、短少、未订购和多送；待登记行单独列出且不计入；无参数。",
}


class ReviewError(ValueError):
    """用户可读的复核失败；页面保留原单并给手填/重试入口。"""


class Citation(BaseModel):
    source: str = Field(default="", max_length=80)
    label: str = Field(default="", max_length=120)
    value: str = Field(default="", max_length=200)


class Judgment(BaseModel):
    severity: Literal["none", "low", "medium", "high"]
    categories: list[str] = Field(default_factory=list, max_length=8)
    rationale: str = Field(min_length=1, max_length=2000)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainties: list[str] = Field(default_factory=list, max_length=8)


class Explanation(BaseModel):
    summary: str = Field(min_length=1, max_length=2000)
    points: list[str] = Field(default_factory=list, max_length=8)
    citations: list[Citation] = Field(default_factory=list, max_length=12)
    uncertainty: str = Field(default="", max_length=500)


class Claim(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=MAX_TEXT)
    citations: list[Citation] = Field(default_factory=list, max_length=12)


class PlanDecision(BaseModel):
    action: str = Field(min_length=1, max_length=40)
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=500)


def _line_view(line: dict[str, Any], include_notes: bool = False) -> dict[str, Any]:
    view = {
        "line_no": int(line["line_no"]),
        "sku": str(line["sku"]),
        "name": str(line["name"]),
        "unit": str(line["unit"]),
        "ordered": int(line["ordered"]),
        "delivered": int(line["delivered"]),
        "actual": line.get("actual"),
        "counted": bool(line.get("counted")),
        "damaged": int(line["damaged"]),
        "usable": int(line["usable"]),
        "diff": int(line["diff"]),
        "status": str(line["status"]),
    }
    if include_notes:
        view["note"] = str(line.get("note") or "")[:200]
    return view


def build_context(result: dict[str, Any], *, include_notes: bool = False) -> dict[str, Any]:
    """只发送复核需要的业务字段；照片、签收人、Key 和原始表单不进模型。"""
    lines = [_line_view(line, include_notes) for line in result.get("lines", [])]
    counts: dict[str, int] = {}
    for line in lines:
        counts[line["status"]] = counts.get(line["status"], 0) + 1
    pending_count = sum(1 for line in lines if not line["counted"])
    return {
        "receipt_id": str(result.get("id", "")),
        "po_name": str(result.get("po_name", ""))[:200],
        "state": str(result.get("state", "open")),
        "revision": int(result.get("revision", 1)),
        "summary": str(result.get("summary", ""))[:2000],
        "counts": counts,
        "pending_count": pending_count,
        "unit_totals": [
            {
                "unit": str(item["unit"]),
                "lines": int(item["lines"]),
                "pending": int(item["pending"]),
                "ordered": int(item["ordered"]),
                "delivered": int(item["delivered"]),
                "actual": int(item["actual"]),
                "damaged": int(item["damaged"]),
                "usable": int(item["usable"]),
                "diff": int(item["diff"]),
            }
            for item in result.get("unit_totals", [])
        ],
        "lines": lines,
        "allowed_tools": ALLOWED_TOOLS,
        "notes_included": include_notes,
    }


def _line_by_no(context: dict[str, Any], line_no: Any) -> dict[str, Any]:
    try:
        wanted = int(line_no)
    except (TypeError, ValueError):
        raise ReviewError("line_no 必须是整数") from None
    for line in context["lines"]:
        if int(line["line_no"]) == wanted:
            return line
    raise ReviewError(f"找不到行号 {wanted}；允许范围 1–{len(context['lines'])}")


def _claim_basis(context: dict[str, Any]) -> dict[str, Any]:
    """只汇总已盘点行；待登记行的数量未知，不能进入索赔金额。"""
    buckets: dict[str, dict[str, Any]] = {}
    lines: list[dict[str, Any]] = []
    pending_lines: list[dict[str, Any]] = []
    for line in context["lines"]:
        if not line["counted"]:
            pending_lines.append(
                {
                    "line_no": line["line_no"],
                    "sku": line["sku"],
                    "name": line["name"],
                    "unit": line["unit"],
                    "ordered": int(line["ordered"]),
                    "status": line["status"],
                    "reason": "尚未盘点，实收数量未知；未计入短少、多送或未订购",
                }
            )
            continue
        short = max(0, int(line["ordered"]) - int(line["usable"])) if int(line["ordered"]) else 0
        over = max(0, int(line["usable"]) - int(line["ordered"])) if int(line["ordered"]) else 0
        unordered = int(line["usable"]) if int(line["ordered"]) == 0 else 0
        damaged = int(line["damaged"])
        if not any((short, over, unordered, damaged)):
            continue
        item = {
            "line_no": line["line_no"],
            "sku": line["sku"],
            "name": line["name"],
            "unit": line["unit"],
            "short": short,
            "over": over,
            "unordered": unordered,
            "damaged": damaged,
            "status": line["status"],
        }
        lines.append(item)
        bucket = buckets.setdefault(
            line["unit"],
            {
                "unit": line["unit"],
                "short": 0,
                "over": 0,
                "unordered": 0,
                "damaged": 0,
                "lines": 0,
            },
        )
        bucket["short"] += short
        bucket["over"] += over
        bucket["unordered"] += unordered
        bucket["damaged"] += damaged
        bucket["lines"] += 1
    units = sorted(buckets.values(), key=lambda item: item["unit"])
    return {
        "units": units,
        "lines": lines,
        "pending_lines": pending_lines,
        "pending_count": len(pending_lines),
        "summary": _basis_summary(units, lines, pending_lines),
        "note": (
            "短少=采购-可用（仅已盘点行）；未订购=无采购行的已盘点可用数；破损单独列；"
            "待登记行数量未知，未计入索赔，需盘点后再确认。"
        ),
    }


def _basis_summary(
    units: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    pending_lines: list[dict[str, Any]],
) -> str:
    parts = []
    for unit in units:
        parts.append(
            f"{unit['unit']}：短少 {unit['short']}、破损 {unit['damaged']}、未订购 {unit['unordered']}、多送 {unit['over']}"
        )
    if lines:
        summary = f"{len(lines)} 行已确认差异；" + "；".join(parts)
    else:
        summary = "没有已确认的索赔差异"
    if pending_lines:
        summary += f"；另有 {len(pending_lines)} 行待登记，数量未知，未计入索赔"
    return summary


def _tool_receipt_context(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": context["summary"],
        "counts": context["counts"],
        "pending_count": context["pending_count"],
        "unit_totals": context["unit_totals"],
        "state": context["state"],
        "revision": context["revision"],
        "quick_summary": (
            f"{len(context['lines'])} 行，异常 {sum(v for k, v in context['counts'].items() if k != '一致')} 行，"
            f"待登记 {context['counts'].get('待登记', 0)} 行。"
        ),
    }


def _tool_discrepancy_lines(context: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    statuses = args.get("statuses") or []
    if not isinstance(statuses, list):
        raise ReviewError("statuses 必须是数组")
    allowed = {"破损", "短少", "多送", "未订购", "未到货", "待登记"}
    bad = [str(item) for item in statuses if str(item) not in allowed]
    if bad:
        raise ReviewError(f"不支持的差异状态：{', '.join(bad)}")
    rows = [
        line
        for line in context["lines"]
        if line["status"] != "一致" and (not statuses or line["status"] in {str(x) for x in statuses})
    ]
    return {
        "lines": rows,
        "count": len(rows),
        "summary": f"异常行 {len(rows)} 行" if rows else "没有异常行",
    }


def _tool_line_context(context: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    line = _line_by_no(context, args.get("line_no"))
    if not line["counted"]:
        return {
            "line": line,
            "calculated": {
                "short": 0,
                "over": 0,
                "unordered": 0,
                "damaged": 0,
                "confirmed": False,
            },
            "pending": True,
            "summary": f"{line['sku']} 行 {line['line_no']}：待登记，实收数量未知，未计入短少",
            "uncertainty": "该行尚未盘点，采购、实收和可用数量不能作为索赔依据；请先完成盘点。",
        }
    short = max(0, int(line["ordered"]) - int(line["usable"])) if int(line["ordered"]) else 0
    over = max(0, int(line["usable"]) - int(line["ordered"])) if int(line["ordered"]) else 0
    return {
        "line": line,
        "calculated": {
            "short": short,
            "over": over,
            "unordered": int(line["usable"]) if int(line["ordered"]) == 0 else 0,
            "damaged": int(line["damaged"]),
            "confirmed": True,
        },
        "pending": False,
        "summary": f"{line['sku']} 行 {line['line_no']}：{line['status']}，差异 {line['diff']} {line['unit']}",
    }


def _tool_claim_basis(context: dict[str, Any]) -> dict[str, Any]:
    return _claim_basis(context)


def execute_tool(name: str, args: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    if name not in ALLOWED_TOOLS:
        raise ReviewError(f"未登记的工具：{name}")
    if not isinstance(args, dict):
        raise ReviewError("工具参数必须是对象")
    if name == "receipt_context":
        return _tool_receipt_context(context)
    if name == "discrepancy_lines":
        return _tool_discrepancy_lines(context, args)
    if name == "line_context":
        return _tool_line_context(context, args)
    if name == "claim_basis":
        return _tool_claim_basis(context)
    raise ReviewError(f"未登记的工具：{name}")


def _resolve_source(context: dict[str, Any], history: list[dict[str, Any]], source: str) -> tuple[str, str] | None:
    source = source.strip()
    if source == "summary":
        return "单据摘要", context["summary"]
    if source.startswith("line:"):
        parts = source.split(".")
        if len(parts) != 2:
            return None
        try:
            line_no = int(parts[0].split(":", 1)[1])
        except ValueError:
            return None
        field = parts[1]
        line = next((item for item in context["lines"] if int(item["line_no"]) == line_no), None)
        if line is None or field not in line:
            return None
        label = f"{line['sku']}（{line['name']}）第 {line_no} 行 · {field}"
        return label[:120], str(line[field])
    if source.startswith("unit:"):
        parts = source.split(".")
        if len(parts) != 2:
            return None
        unit_name = parts[0].split(":", 1)[1]
        field = parts[1]
        unit = next((item for item in context["unit_totals"] if item["unit"] == unit_name), None)
        if unit is None or field not in unit:
            return None
        return f"单位 {unit_name} · {field}", str(unit[field])
    if source.startswith("tool:"):
        try:
            step_no = int(source.split(":", 1)[1])
        except ValueError:
            return None
        step = next((item for item in history if int(item.get("step", 0)) == step_no), None)
        if step is None or step.get("error"):
            return None
        return f"工具 {step['tool']} 第 {step_no} 步", str(step.get("summary") or "")[:200]
    return None


def _normalize_citations(
    context: dict[str, Any], history: list[dict[str, Any]], raw: list[Citation]
) -> tuple[list[dict[str, str]], list[str]]:
    citations: list[dict[str, str]] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for citation in raw:
        source = citation.source.strip()
        if not source or source in seen:
            continue
        resolved = _resolve_source(context, history, source)
        if resolved is None:
            dropped.append(source)
            continue
        label, value = resolved
        citations.append({"source": source, "label": label, "value": value})
        seen.add(source)
    return citations, dropped


def _parse_judgment(payload: dict[str, Any], context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        judgment = Judgment.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型判断字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, judgment.citations)
    uncertainties = [str(item)[:300] for item in judgment.uncertainties] + [f"来源未定位：{item}" for item in dropped]
    pending_count = int(context.get("pending_count", 0))
    if pending_count and not any("待登记" in item for item in uncertainties):
        uncertainties.append(f"{pending_count} 行待登记，尚未盘点；相关数量未计入短少")
    return {
        "severity": judgment.severity,
        "categories": [str(item)[:40] for item in judgment.categories],
        "rationale": judgment.rationale,
        "citations": citations,
        "uncertainties": uncertainties,
    }


def _parse_explanation(
    payload: dict[str, Any], context: dict[str, Any], history: list[dict[str, Any]]
) -> dict[str, Any]:
    try:
        explanation = Explanation.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型解释字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, explanation.citations)
    uncertainty = explanation.uncertainty
    if dropped:
        uncertainty = (uncertainty + "；" if uncertainty else "") + f"来源未定位：{', '.join(dropped)}"
    pending_count = int(context.get("pending_count", 0))
    if pending_count and "待登记" not in uncertainty:
        uncertainty = (uncertainty + "；" if uncertainty else "") + f"{pending_count} 行待登记，尚未盘点，未计入短少"
    return {
        "summary": explanation.summary,
        "points": [str(item)[:500] for item in explanation.points],
        "citations": citations,
        "uncertainty": uncertainty,
    }


def _parse_claim(payload: dict[str, Any], context: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        claim = Claim.model_validate(payload)
    except ValidationError as exc:
        raise ReviewError(f"模型生成字段不符合约定：{exc.errors()[0].get('msg', '校验失败')}") from None
    citations, dropped = _normalize_citations(context, history, claim.citations)
    body = claim.body.strip()
    if not body:
        raise ReviewError("模型没有生成可保存的索赔草稿")
    pending_count = int(context.get("pending_count", 0))
    pending_notice = ""
    if pending_count:
        pending_notice = f"待核实：{pending_count} 行尚未盘点，未计入本次短少；请盘点后再确认索赔数量。"
        if pending_notice not in body:
            body = (body[: MAX_TEXT - len(pending_notice) - 2].rstrip() + "\n\n" + pending_notice).strip()
    return {
        "title": claim.title,
        "body": body,
        "citations": citations,
        "dropped_sources": dropped,
        "pending_notice": pending_notice,
        "saved_at": "",
        "edited_at": "",
    }


def run_review(
    result: dict[str, Any],
    client: ModelClient,
    receipt_id: str,
    model_label: str = "",
    *,
    include_notes: bool = False,
    tool_executor: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    tool_call = tool_executor or execute_tool

    context = build_context({**result, "id": receipt_id}, include_notes=include_notes)
    first = tool_call("receipt_context", {}, context)
    history: list[dict[str, Any]] = [
        {
            "step": 1,
            "tool": "receipt_context",
            "args": {},
            "summary": first["quick_summary"],
            "result": first,
        }
    ]
    stop_reason = "step_limit"
    for step_no in range(2, MAX_STEPS + 1):
        try:
            raw = client.plan_receipt(context, history)
            decision = PlanDecision.model_validate(raw)
        except ModelError:
            raise
        except ValidationError:
            stop_reason = "invalid_action"
            break
        if decision.action == "finish":
            stop_reason = "finished"
            history.append(
                {
                    "step": step_no,
                    "tool": "finish",
                    "args": {},
                    "summary": decision.reason or "模型判断资料已足够，结束规划",
                    "result": {},
                }
            )
            break
        key = (decision.action, json.dumps(decision.args, ensure_ascii=False, sort_keys=True))
        if any(
            item["tool"] == decision.action
            and json.dumps(item.get("args", {}), ensure_ascii=False, sort_keys=True) == key[1]
            for item in history
        ):
            stop_reason = "duplicate_action"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": "重复调用同一工具和参数，已停止",
                    "summary": "重复动作，已停止",
                }
            )
            break
        try:
            tool_result = tool_call(decision.action, decision.args, context)
        except ReviewError as exc:
            stop_reason = "tool_error"
            history.append(
                {
                    "step": step_no,
                    "tool": decision.action,
                    "args": decision.args,
                    "error": str(exc),
                    "summary": f"工具失败：{exc}",
                }
            )
            continue
        history.append(
            {
                "step": step_no,
                "tool": decision.action,
                "args": decision.args,
                "summary": str(tool_result.get("summary") or "工具返回结果"),
                "result": tool_result,
            }
        )
        stop_reason = "max_steps"
    if stop_reason == "step_limit":
        stop_reason = "max_steps"
    judgment = _parse_judgment(client.judge_receipt(context, history), context, history)
    explanation = _parse_explanation(client.explain_receipt(context, history, judgment), context, history)
    claim = _parse_claim(client.generate_claim(context, history, judgment, explanation), context, history)
    severity_label = {
        "none": "无异常",
        "low": "低",
        "medium": "中",
        "high": "高",
    }.get(judgment["severity"], judgment["severity"])
    return {
        "mode": "receipt-review",
        "receipt_id": receipt_id,
        "receipt_title": str(result.get("title", "到货差异单")),
        "po_name": str(result.get("po_name", "")),
        "state": str(result.get("state", "open")),
        "source_revision": int(result.get("revision", 1)),
        "pending_count": int(context["pending_count"]),
        "revision": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model_label": model_label,
        "sent_scope": {
            "include_notes": include_notes,
            "fields": "单据摘要、SKU、品名、单位、采购/送货/实收/破损/可用/差异/状态"
            + ("、行备注" if include_notes else ""),
            "excluded": "照片、签收人、模型 Key、原始表单和联系方式",
        },
        "judgment": judgment,
        "explanation": explanation,
        "claim": claim,
        "tool_trace": history,
        "stop_reason": stop_reason,
        "severity_label": severity_label,
        "summary": f"{severity_label}风险 · {judgment['rationale'][:80]}",
    }


__all__ = [
    "ALLOWED_TOOLS",
    "Claim",
    "Explanation",
    "Judgment",
    "PlanDecision",
    "ReviewError",
    "build_context",
    "execute_tool",
    "run_review",
]
