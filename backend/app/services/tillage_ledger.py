"""耕耘完成地段台账：同一田块内按亩数区间去重计量，完成事实仍留在各条记录上。"""
from __future__ import annotations

from typing import Any, Iterable

# 原始作业优先于补报，补报优先于备机接续：迟到补报可以覆盖备机尚未实际核销的范围，
# 但不会改写已查实原作业的驾驶员和地段。
RECORD_PRIORITY = {"原始作业": 0, "补报": 1, "接续作业": 2}
DEFAULT_TYPE = "原始作业"
# 只有查实的完工才进入完成量；草稿、待确认的登记只占位提醒，不占用亩数。
COUNTED_STATUSES = ("已确认", "已收工")


def number(value: Any) -> float | None:
    """把“6”“6亩”“6.5 亩”之类的登记值转成亩数。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 4)
    text = str(value).strip().replace("亩", "").replace(",", "")
    if not text:
        return None
    try:
        return round(float(text), 4)
    except ValueError:
        return None


def measure(value: float) -> int | float:
    """计数结果：整亩返回整数，其余保留两位小数。"""
    rounded = round(float(value), 2)
    return int(rounded) if rounded == int(rounded) else rounded


def span_of(row: dict[str, Any]) -> tuple[float, float] | None:
    start = number(row.get("起亩"))
    end = number(row.get("止亩"))
    if start is None or end is None or end <= start:
        return None
    return start, end


def span_text(span: tuple[float, float]) -> str:
    return f"{measure(span[0])}-{measure(span[1])}亩"


def normalize_span(start: Any, end: Any) -> tuple[float, float] | None:
    left, right = number(start), number(end)
    if left is None or right is None:
        return None
    if right < left:
        left, right = right, left
    if right == left:
        return None
    return left, right


def union(intervals: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def length(intervals: Iterable[tuple[float, float]]) -> float:
    return sum(end - start for start, end in intervals)


def subtract(
    spans: Iterable[tuple[float, float]], taken: Iterable[tuple[float, float]]
) -> list[tuple[float, float]]:
    """返回 spans 中尚未被 taken 覆盖的区间。"""
    blockers = union(taken)
    free: list[tuple[float, float]] = []
    for start, end in spans:
        cursor = start
        for block_start, block_end in blockers:
            if block_end <= cursor or block_start >= end:
                continue
            if block_start > cursor:
                free.append((cursor, min(block_start, end)))
            cursor = max(cursor, block_end)
            if cursor >= end:
                break
        if cursor < end:
            free.append((cursor, end))
    return free


def priority_of(row: dict[str, Any]) -> int:
    return RECORD_PRIORITY.get(str(row.get("记录类型") or DEFAULT_TYPE), 2)


def is_counted(row: dict[str, Any]) -> bool:
    return str(row.get("status") or "") in COUNTED_STATUSES


def active_rows(
    rows: Iterable[dict[str, Any]],
    field_code: str,
    exclude_ids: Iterable[int] | None = None,
) -> list[dict[str, Any]]:
    expected = str(field_code or "").casefold()
    skipped = {int(value) for value in (exclude_ids or ())}
    return [
        row for row in rows
        if span_of(row)
        and is_counted(row)
        and int(row.get("id", 0)) not in skipped
        and str(row.get("田块编号") or "").casefold() == expected
        and row.get("status") != "已撤回"
    ]


def credited_spans(
    rows: Iterable[dict[str, Any]],
    field_code: str,
    exclude_ids: Iterable[int] | None = None,
) -> list[tuple[float, float]]:
    spans = [
        span for row in active_rows(rows, field_code, exclude_ids)
        if (span := span_of(row))
    ]
    return union(spans)


def free_spans(
    rows: Iterable[dict[str, Any]],
    field_code: str,
    requested: tuple[float, float],
    exclude_ids: Iterable[int] | None = None,
) -> list[tuple[float, float]]:
    return subtract([requested], credited_spans(rows, field_code, exclude_ids))


def recompute_field(rows: list[dict[str, Any]], field_code: str) -> float:
    """按优先级重算同一田块各记录的核定亩数，重叠部分只计一次。

    结果写回每条记录的“核定亩数 / 冲突亩数 / 范围冲突 / 计亩说明”。
    返回该田块累计完成亩数（已去重）。
    """
    entries = active_rows(rows, field_code)
    entries.sort(key=lambda row: (priority_of(row), int(row.get("id", 0))))
    taken: list[tuple[float, float]] = []
    for row in entries:
        span = span_of(row)
        assert span is not None
        free = subtract([span], taken)
        credited = length(free)
        reported = span[1] - span[0]
        overlap = reported - credited
        row["完成亩数"] = measure(reported)
        row["核定亩数"] = measure(credited)
        row["冲突亩数"] = measure(overlap)
        row["范围冲突"] = overlap > 1e-9
        if overlap > 1e-9:
            row["计亩说明"] = (
                f"{span_text(span)} 与已有完成地段重叠 {measure(overlap)} 亩，只计一次"
            )
        else:
            row["计亩说明"] = f"{span_text(span)} 全部计入完成量"
        taken = union([*taken, span])
    return length(taken)


def summarize_field(rows: Iterable[dict[str, Any]], field_code: str) -> dict[str, Any]:
    """按地段列出完成事实，标明每段实际是哪台机、哪位驾驶员做的。"""
    selected = active_rows(rows, field_code)
    selected.sort(key=lambda row: (priority_of(row), int(row.get("id", 0))))
    segments = []
    for row in selected:
        span = span_of(row)
        assert span is not None
        segments.append({
            "记录id": row.get("id"),
            "登记编号": row.get("登记编号"),
            "地段编号": row.get("地段编号"),
            "作业范围": span_text(span),
            "起亩": measure(span[0]),
            "止亩": measure(span[1]),
            "实际驾驶员": row.get("实际驾驶员") or row.get("驾驶员"),
            "农机编号": row.get("农机编号"),
            "记录类型": row.get("记录类型") or DEFAULT_TYPE,
            "原作业编号": row.get("原作业编号"),
            "接续联编号": row.get("接续联编号"),
            "核定亩数": number(row.get("核定亩数")) or 0,
            "是否冲突": bool(row.get("范围冲突")),
            "计亩说明": row.get("计亩说明"),
        })
    total = length(union(span for row in selected if (span := span_of(row))))
    return {
        "field_code": field_code,
        "total": measure(total),
        "segments": segments,
        "conflicts": [item for item in segments if item["是否冲突"]],
    }
