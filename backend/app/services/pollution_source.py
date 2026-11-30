"""污染源排查领域服务：领用已验证回算情景作为溯源依据，并持续回查其有效性。

核心规则：
- 「领用情景」只能选择模型模拟模块中已验证、且实际覆盖目标点位与目标时刻的场次；
  未验证（待模拟/模拟中/已提交）场次不允许成为有效溯源选项。
- 领用时留存快照（实际采用时段、命中地点、阈值条件、模型参数），提交后仍可回查
  当时到底采用了哪段时段、命中了哪个地点，不被后续边界更正篡改历史。
- 排查记录读取时实时回查依据：若原领用场次被验证员更正为不再覆盖目标点，
  依据状态变为「需重新确认」，排查入口必须看得出本轮要重新确认取证点；
  补报的新场次覆盖目标点时，可重新领用后再确认来源。
"""
from __future__ import annotations

from typing import Any

from app.services import coverage as cov
from app.services.base import BaseModuleService
from app.services.model_simulation import ModelSimulationService
from app.store import store

# 依据有效性状态。
BASIS_VALID = "有效"
BASIS_RECHECK = "需重新确认"
BASIS_NONE = "未领用"


class PollutionSourceService(BaseModuleService):
    MODULE = "pollution_source"
    ENTITY = "排查记录"
    OPERATION_TERM = "开始排查"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "排查区域", "污染类型", "疑似来源", "污染程度", "排查人员", "排查日期",
        "目标点位", "目标时刻", "排查状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["排查区域", "污染类型", "疑似来源"]
    STATUS_ORDER = ["待排查", "排查中", "已提交", "已确认"]
    ACTION_RULES = {"开始排查": "排查中", "提交结果": "已提交", "确认来源": "已确认"}
    NEGATIVE_ACTIONS = []

    def __init__(self, model_service: ModelSimulationService) -> None:
        self.model_service = model_service

    # ---- 动作流转 -----------------------------------------------------

    def _run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "领用情景":
            return self._adopt_scenario(entry, context)

        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action == "提交结果":
            if not entry.get("领用情景id"):
                return None, "尚未领用回算情景，不能提交排查结果"
            # 提交即冻结采用依据快照，供之后回查实际采用时段与命中地点。
            entry["提交时依据快照"] = self._snapshot_basis(entry)
        if action == "确认来源":
            basis = self._evaluate_basis(entry)
            if not entry.get("领用情景id"):
                return None, "尚未领用回算情景，不能确认来源"
            if basis["依据状态"] != BASIS_VALID:
                return None, "当前溯源依据已不覆盖目标点位/时刻，请重新领用有效场次后再确认来源"

        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def _adopt_scenario(
        self, entry: dict[str, Any], context: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        raw_id = context.get("模拟记录id")
        try:
            scenario_id = int(raw_id)
        except (TypeError, ValueError):
            return None, "领用情景缺少有效的模拟记录id"
        scenario = store.find(self.model_service.MODULE, scenario_id)
        if scenario is None:
            return None, f"模拟记录 {scenario_id} 不存在或已归档"
        if not cov.is_verified(scenario):
            return None, "未验证场次不能作为有效溯源选项，请选择已验证的回算情景"

        target_point = str(context.get("目标点位") or entry.get("目标点位") or "").strip()
        target_time = str(context.get("目标时刻") or entry.get("目标时刻") or "").strip()
        if not target_point:
            return None, "缺少目标点位，无法核对覆盖区"
        moment = cov.parse_moment(target_time)
        if moment is None:
            return None, "目标时刻格式无法识别，应为 YYYY-MM-DDTHH:MM:SS"
        if not cov.covers_point(scenario, target_point):
            return None, "该回算情景的实际覆盖区不包含目标点位，不能领用"
        if not cov.covers_moment(scenario, moment):
            return None, "该回算情景的覆盖时段不包含目标时刻，不能领用"

        # 记录/刷新排查目标，便于之后持续回查。
        entry["目标点位"] = target_point
        entry["目标时刻"] = target_time
        entry["领用情景id"] = scenario_id
        entry["领用依据"] = self._snapshot(scenario, target_point, target_time)
        entry.setdefault("领用历史", []).append(
            {"模拟记录id": scenario_id, "命中地点": target_point, "目标时刻": target_time}
        )
        return entry, f"已领用模拟记录 {scenario_id} 作为溯源依据"

    # ---- 依据快照与实时回查 -------------------------------------------

    @staticmethod
    def _snapshot(scenario: dict[str, Any], point: str, time_text: str) -> dict[str, Any]:
        return {
            "模拟记录id": scenario["id"],
            "模拟主题": scenario.get("模拟主题", ""),
            "监测站点": scenario.get("监测站点", ""),
            "阈值条件": scenario.get("阈值条件", ""),
            "模型类型": scenario.get("模型类型", ""),
            "输入参数": scenario.get("输入参数", ""),
            "命中地点": point,
            "目标时刻": time_text,
            "实际采用时段": {
                "开始": scenario.get("覆盖开始时间", ""),
                "结束": scenario.get("覆盖结束时间", ""),
            },
            "发布时间": scenario.get("发布时间", ""),
        }

    def _snapshot_basis(self, entry: dict[str, Any]) -> dict[str, Any]:
        snapshot = dict(entry.get("领用依据") or {})
        snapshot["冻结说明"] = "提交排查结果时冻结，回查以该快照为准"
        return snapshot

    def _evaluate_basis(self, entry: dict[str, Any]) -> dict[str, Any]:
        """实时回查领用依据当前是否仍覆盖原目标点/时刻。"""
        scenario_id = entry.get("领用情景id")
        if not scenario_id:
            return {
                "依据状态": BASIS_NONE,
                "可巡查": False,
                "可确认来源": False,
                "提示": "尚未领用回算情景",
            }
        point = str(entry.get("目标点位") or "").strip()
        time_text = str(entry.get("目标时刻") or "").strip()
        still_covers = self.model_service.traceable(int(scenario_id), point, time_text)
        if still_covers:
            return {
                "依据状态": BASIS_VALID,
                "可巡查": True,
                "可确认来源": True,
                "提示": "领用依据仍覆盖目标点位与目标时刻，可继续巡查并确认来源",
            }
        return {
            "依据状态": BASIS_RECHECK,
            "可巡查": False,
            "可确认来源": False,
            "提示": "原领用场次的覆盖边界已更正、不再覆盖目标点位，本轮需重新确认取证点",
        }

    def enrich(self, entry: dict[str, Any]) -> dict[str, Any]:
        result = dict(entry)
        result.update(self._evaluate_basis(entry))
        return result
