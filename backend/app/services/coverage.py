"""回算情景的覆盖区与覆盖时段判定工具。

回算情景记录的是模型实际回算过的空间网格（覆盖点位集合）和时间窗口。
溯源检索必须以「实际回算覆盖区 + 目标时刻」为准，发布时间只用于审计，
不能把发布晚、但根本没覆盖目标时段的运行算成命中。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable


def parse_moment(value: Any) -> datetime | None:
    """宽松解析 ISO 8601 时刻；兼容 ``2026-11-01 08:00`` 这类空格分隔写法。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    normalized = text.replace(" ", "T")
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def coverage_points(entry: dict[str, Any]) -> list[str]:
    """回算实际覆盖的点位（网格单元编号），保持登记顺序并去重。"""
    raw = entry.get("覆盖点位")
    if raw is None:
        return []
    if isinstance(raw, str):
        candidates = [part.strip() for part in raw.replace("，", ",").split(",")]
    elif isinstance(raw, Iterable):
        candidates = [str(part).strip() for part in raw]
    else:
        candidates = [str(raw).strip()]
    seen: set[str] = set()
    points: list[str] = []
    for point in candidates:
        if point and point not in seen:
            seen.add(point)
            points.append(point)
    return points


def covers_point(entry: dict[str, Any], point: str) -> bool:
    target = str(point or "").strip()
    return bool(target) and target in coverage_points(entry)


def covers_moment(entry: dict[str, Any], moment: datetime) -> bool:
    """目标时刻是否落在回算实际覆盖时段内（闭区间）。"""
    start = parse_moment(entry.get("覆盖开始时间"))
    end = parse_moment(entry.get("覆盖结束时间"))
    if start is None or end is None:
        return False
    if start > end:
        start, end = end, start
    return start <= moment <= end


def is_verified(entry: dict[str, Any]) -> bool:
    """只有走完验证流程、状态为「已验证」的场次才能成为有效溯源选项。"""
    return entry.get("status") == "已验证"
