"""模型模拟领域服务：回算情景的登记、验证、边界维护与溯源候选检索。

与通用列表检索不同，溯源候选检索按「实际回算覆盖区 + 目标时刻」做精确命中：
- 空间命中：目标点位必须在该场次实际回算的网格点位集合内；
- 时间命中：目标时刻必须落在回算覆盖时段（覆盖开始/结束时间）内；
- 资格门槛：只有「已验证」场次可作为有效溯源选项；
- 发布时间仅作审计字段，发布再晚也不能把不覆盖目标时段的运行算入。

同站多个阈值条件的运行各自保留独立模型参数，互不合并。
"""
from __future__ import annotations

from typing import Any

from app.services import coverage as cov
from app.services.base import BaseModuleService
from app.store import store

# 已验证状态：只有该状态的回算场次具备溯源资格。
VERIFIED_STATUS = "已验证"


class ModelSimulationService(BaseModuleService):
    MODULE = "model_simulation"
    ENTITY = "模拟记录"
    OPERATION_TERM = "开始模拟"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "模拟主题", "模型类型", "输入参数", "模拟结果", "验证状态",
        "监测站点", "阈值条件", "覆盖点位", "覆盖开始时间", "覆盖结束时间",
        "发布时间", "操作人", "模拟日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["模拟主题", "模型类型", "输入参数"]
    STATUS_ORDER = ["待模拟", "模拟中", "已提交", "已验证"]
    ACTION_RULES = {"开始模拟": "模拟中", "提交结果": "已提交", "验证结果": "已验证"}
    NEGATIVE_ACTIONS = []

    # 溯源候选检索的时空索引：按数据指纹缓存，写操作后指纹变化即自动重建。
    _index_fingerprint: tuple[Any, ...] | None = None
    _point_index: dict[str, list[int]]

    # ---- 登记与动作 ---------------------------------------------------

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        # 覆盖点位统一规整成列表存储，避免前端/脚本传入字符串时口径不一致。
        entry["覆盖点位"] = cov.coverage_points(values)
        return entry, []

    def _run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "更正覆盖边界":
            return self._correct_boundary(entry_id, context)
        result = super()._run_action(entry_id, action, context)
        entry, message = result
        if entry is not None and action == "验证结果":
            # 验证状态字段与流转状态保持一致，列表里可以直接看出是否已验证。
            entry["验证状态"] = VERIFIED_STATUS
        return result

    def _correct_boundary(
        self, entry_id: int, context: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        """验证员更正已验证场次的实际覆盖边界（覆盖点位与/或覆盖时段）。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != VERIFIED_STATUS:
            return None, "仅已验证场次允许更正覆盖边界"
        changed: list[str] = []
        if "覆盖点位" in context:
            points = cov.coverage_points(context)
            if not points:
                return None, "更正后的覆盖点位不能为空"
            entry["覆盖点位"] = points
            changed.append("覆盖点位")
        if "覆盖开始时间" in context or "覆盖结束时间" in context:
            start = cov.parse_moment(context.get("覆盖开始时间", entry.get("覆盖开始时间")))
            end = cov.parse_moment(context.get("覆盖结束时间", entry.get("覆盖结束时间")))
            if start is None or end is None:
                return None, "覆盖开始/结束时间格式无法识别"
            if start > end:
                return None, "覆盖开始时间不能晚于覆盖结束时间"
            entry["覆盖开始时间"] = context.get("覆盖开始时间", entry.get("覆盖开始时间"))
            entry["覆盖结束时间"] = context.get("覆盖结束时间", entry.get("覆盖结束时间"))
            changed.append("覆盖时段")
        if not changed:
            return None, "未提供需要更正的覆盖点位或覆盖时段"
        entry.setdefault("边界更正记录", []).append(
            {"字段": changed, "说明": str(context.get("说明") or "验证员更正覆盖边界")}
        )
        return entry, f"{self.ENTITY}覆盖边界已更正（{'、'.join(changed)}）"

    # ---- 时空索引与溯源候选检索 ---------------------------------------

    def _fingerprint(self) -> tuple[Any, ...]:
        rows = store.rows(self.MODULE)
        return tuple(
            (
                row.get("id"),
                row.get("status"),
                tuple(cov.coverage_points(row)),
                row.get("覆盖开始时间"),
                row.get("覆盖结束时间"),
            )
            for row in rows
        )

    def _ensure_index(self) -> dict[str, list[int]]:
        """构建 点位 -> 已验证场次 id 列表 的倒排索引，空间过滤先于时间过滤。"""
        fingerprint = self._fingerprint()
        if self._index_fingerprint == fingerprint:
            return self._point_index
        index: dict[str, list[int]] = {}
        for row in store.rows(self.MODULE):
            if not cov.is_verified(row):
                continue
            for point in cov.coverage_points(row):
                index.setdefault(point, []).append(int(row["id"]))
        self._point_index = index
        self._index_fingerprint = fingerprint
        return index

    def trace_candidates(
        self,
        *,
        target_point: str,
        target_time: str,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int, str | None]:
        """按实际回算覆盖区和目标时刻检索可用于溯源的已验证场次。

        返回 (当前页场次, 命中总数, 错误信息)。发布时间不参与命中判定。
        """
        point = str(target_point or "").strip()
        if not point:
            return [], 0, "目标点位不能为空"
        moment = cov.parse_moment(target_time)
        if moment is None:
            return [], 0, "目标时刻格式无法识别，应为 YYYY-MM-DDTHH:MM:SS"

        index = self._ensure_index()
        candidate_ids = index.get(point, [])
        hits: list[dict[str, Any]] = []
        for entry_id in candidate_ids:
            entry = store.find(self.MODULE, entry_id)
            # 双重判定：索引保证点位命中，这里再按实际覆盖时段过滤目标时刻。
            if entry is None or not cov.is_verified(entry):
                continue
            if cov.covers_point(entry, point) and cov.covers_moment(entry, moment):
                hits.append(self.enrich(dict(entry)))
        hits.sort(key=lambda row: (row.get("发布时间") or "", int(row["id"])))
        total = len(hits)
        start = (page - 1) * size
        return hits[start:start + size], total, None

    def traceable(self, entry_id: int, target_point: str, target_time: str) -> bool:
        """供排查模块调用：某场次此刻是否仍是该目标点/时刻的有效溯源依据。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None or not cov.is_verified(entry):
            return False
        moment = cov.parse_moment(target_time)
        if moment is None:
            return False
        return cov.covers_point(entry, target_point) and cov.covers_moment(entry, moment)
