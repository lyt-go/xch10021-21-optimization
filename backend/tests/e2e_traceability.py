"""溯源与污染源排查端到端测试。

覆盖业务故事：
1. 溯源候选按实际覆盖区 + 目标时刻过滤，晚发布但不覆盖目标时段的场次不命中；
2. 同站多阈值运行保留独立模型参数；未验证场次不能成为有效溯源选项；
3. 排查人领用第一个已验证场次并提交，快照冻结实际采用时段与命中地点；
4. 验证员更正原场次覆盖边界（目标点 -> 仅邻区），并补报一场覆盖目标点的运行；
5. 两个操作处理期间读取排查记录，能看出依据已失效、需重新确认取证点；
6. 重新领用补报场次后恢复确认来源资格；翻页候选与排查入口回查一致。

直接用服务层 + 临时 SQLite 仓库运行，不依赖网络或第三方测试框架：
    python -I backend/tests/e2e_traceability.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["WORKBENCH_DB"] = str(Path(tmp) / "trace.sqlite3")
        # 延迟导入，确保 Store 使用临时数据库路径。
        from app.services import service_for
        from app.services.model_simulation import ModelSimulationService
        from app.services.pollution_source import (
            BASIS_RECHECK,
            BASIS_VALID,
            PollutionSourceService,
        )

        models: ModelSimulationService = service_for("model_simulation")  # type: ignore[assignment]
        pollution: PollutionSourceService = service_for("pollution_source")  # type: ignore[assignment]

        target_point = "G-101"
        target_time = "2026-11-20T08:00:00"
        failures: list[str] = []

        def check(name: str, condition: bool, detail: str = "") -> None:
            status = "PASS" if condition else "FAIL"
            print(f"[{status}] {name}" + (f" -> {detail}" if detail else ""))
            if not condition:
                failures.append(name)

        # ---- 1. 溯源候选检索：时空精确命中 ------------------------------
        items, total, error = models.trace_candidates(
            target_point=target_point, target_time=target_time)
        check("检索无参数错误", error is None, str(error))
        hit_ids = [row["id"] for row in items]
        # id=1、id=2 覆盖 G-101 且覆盖时段包含目标时刻；id=3 未验证；id=4 时段不覆盖。
        check("命中第一个已验证场次(id=1)", 1 in hit_ids, str(hit_ids))
        check("命中同站第二阈值场次(id=2)", 2 in hit_ids, str(hit_ids))
        check("未验证场次(id=3)不得命中", 3 not in hit_ids, str(hit_ids))
        check("晚发布但不覆盖目标时段的场次(id=4)不得命中", 4 not in hit_ids, str(hit_ids))
        check("候选总数为2", total == 2, str(total))

        # ---- 2. 同站多阈值保留模型参数区别 ------------------------------
        row1 = models.get_entry(1)
        row2 = models.get_entry(2)
        check("同站站点一致", row1["监测站点"] == row2["监测站点"] == "ST-A排污口")
        check("阈值条件不同且被保留", row1["阈值条件"] != row2["阈值条件"],
              f"{row1['阈值条件']} vs {row2['阈值条件']}")
        check("输入参数不同且被保留", row1["输入参数"] != row2["输入参数"])

        # ---- 3. 未验证场次不能领用 --------------------------------------
        case = pollution.get_entry(1)
        _, msg = pollution.run_action(1, "开始排查", {})
        _, msg = pollution.run_action(
            1, "领用情景", {"模拟记录id": 3, "目标点位": target_point, "目标时刻": target_time})
        check("未验证场次领用被拒绝", msg is not None and "未验证" in msg, msg)

        # 不覆盖目标点的已验证场次同样拒绝。
        _, msg = pollution.run_action(
            1, "领用情景", {"模拟记录id": 4, "目标点位": target_point, "目标时刻": target_time})
        check("不覆盖目标点的场次领用被拒绝", msg is not None and "覆盖区" in msg, msg)

        # 领用第一个已验证场次。
        adopted, msg = pollution.run_action(
            1, "领用情景", {"模拟记录id": 1, "目标点位": target_point, "目标时刻": target_time})
        check("领用第一个已验证场次成功", adopted is not None, msg)
        check("领用后依据状态为有效", adopted["依据状态"] == BASIS_VALID, adopted["依据状态"])
        check("可开始巡查", adopted["可巡查"] is True)

        # 提交排查结果，冻结依据快照。
        submitted, msg = pollution.run_action(1, "提交结果", {})
        check("提交排查结果成功", submitted is not None and submitted["status"] == "已提交", msg)
        snapshot = submitted.get("提交时依据快照", {})
        check("快照记录命中地点", snapshot.get("命中地点") == target_point, str(snapshot))
        check("快照记录实际采用时段",
              snapshot.get("实际采用时段") == {"开始": "2026-11-20T00:00:00",
                                              "结束": "2026-11-21T00:00:00"},
              str(snapshot.get("实际采用时段")))
        check("快照保留模型参数", "3倍" in str(snapshot.get("输入参数")), str(snapshot.get("输入参数")))

        # 未领用依据的记录不允许提交。
        _, msg = pollution.run_action(2, "提交结果", {})
        check("无依据提交被拒绝", msg is not None and "尚未领用" in msg, msg)

        # ---- 4. 验证员更正覆盖边界 + 补报新运行 -------------------------
        # 原场次从覆盖 G-101 改为只覆盖邻区 G-102/G-103。
        corrected, msg = models.run_action(
            1, "更正覆盖边界",
            {"覆盖点位": ["G-102", "G-103"], "说明": "复核网格边界，G-101不在本轮回算区"})
        check("覆盖边界更正成功", corrected is not None, msg)
        check("原场次不再覆盖目标点", target_point not in corrected["覆盖点位"],
              str(corrected["覆盖点位"]))

        # 非已验证场次不允许更正边界。
        _, msg = models.run_action(3, "更正覆盖边界", {"覆盖点位": ["G-101"]})
        check("未验证场次更正边界被拒绝", msg is not None and "已验证" in msg, msg)

        # 补报一场仍覆盖目标点的已验证运行。
        new_run, missing = models.create_entry({
            "模拟主题": "A排污口补报回算（覆盖原目标点）",
            "模型类型": "拉格朗日粒子扩散模型",
            "输入参数": "扩散系数0.80；释放时长6h；阈值条件=浓度3倍背景值（补报）",
            "监测站点": "ST-A排污口",
            "阈值条件": "浓度3倍背景值（补报）",
            "覆盖点位": ["G-101", "G-102"],
            "覆盖开始时间": "2026-11-20T00:00:00",
            "覆盖结束时间": "2026-11-21T00:00:00",
            "发布时间": "2026-11-30T12:30:00",
        })
        check("补报场次登记成功", new_run is not None, str(missing))
        new_id = new_run["id"]
        models.run_action(new_id, "开始模拟", {})
        models.run_action(new_id, "提交结果", {})
        verified, msg = models.run_action(new_id, "验证结果", {})
        check("补报场次完成验证", verified is not None and verified["status"] == "已验证", msg)
        check("验证动作同步验证状态字段", verified["验证状态"] == "已验证")

        # ---- 5. 并发处理期间读取排查记录：看得出需重新确认 --------------
        case = pollution.get_entry(1)
        check("边界更正后依据状态变为需重新确认",
              case["依据状态"] == BASIS_RECHECK, case["依据状态"])
        check("本轮不可按原依据巡查", case["可巡查"] is False)
        check("本轮不具备确认来源资格", case["可确认来源"] is False)
        # 历史快照仍保留原采用时段与命中地点，可回查。
        check("提交快照未被边界更正篡改",
              case["提交时依据快照"]["命中地点"] == target_point)
        check("领用历史保留原场次记录",
              any(item["模拟记录id"] == 1 for item in case.get("领用历史", [])))

        # 确认来源必须被拒绝。
        _, msg = pollution.run_action(1, "确认来源", {})
        check("依据失效时确认来源被拒绝", msg is not None and "重新领用" in msg, msg)

        # 此时溯源候选：原场次(id=1)已退出，补报场次(new_id)进入。
        items, total, _ = models.trace_candidates(
            target_point=target_point, target_time=target_time)
        hit_ids = [row["id"] for row in items]
        check("更正后原场次退出候选", 1 not in hit_ids, str(hit_ids))
        check("补报场次进入候选", new_id in hit_ids, str(hit_ids))

        # ---- 6. 重新领用补报场次，恢复确认资格 --------------------------
        readopted, msg = pollution.run_action(
            1, "领用情景",
            {"模拟记录id": new_id, "目标点位": target_point, "目标时刻": target_time})
        check("重新领用补报场次成功", readopted is not None, msg)
        check("重新领用后依据恢复有效", readopted["依据状态"] == BASIS_VALID)
        check("恢复确认来源资格", readopted["可确认来源"] is True)
        check("领用历史保留两次领用", len(readopted.get("领用历史", [])) == 2,
              str(readopted.get("领用历史")))

        confirmed, msg = pollution.run_action(1, "确认来源", {})
        check("确认来源成功", confirmed is not None and confirmed["status"] == "已确认", msg)

        # ---- 7. 翻页与入口回查一致性 ------------------------------------
        page_one, total_p1, _ = models.trace_candidates(
            target_point=target_point, target_time=target_time, page=1, size=1)
        page_two, total_p2, _ = models.trace_candidates(
            target_point=target_point, target_time=target_time, page=2, size=1)
        check("分页总数一致", total_p1 == total_p2 == 2, f"{total_p1}/{total_p2}")
        check("两页返回不同场次",
              {page_one[0]["id"]} != {page_two[0]["id"]},
              f"{page_one[0]['id']} vs {page_two[0]['id']}")

        # 排查入口列表中的有效性与单条回查一致。
        listed, list_total = pollution.list_entries(page=1, size=20)
        first = next(row for row in listed if row["id"] == 1)
        check("排查入口列表带依据状态", first["依据状态"] == BASIS_VALID)
        check("排查入口列表带确认资格标记", first["可确认来源"] is True)
        check("列表总数正确", list_total == 3, str(list_total))

        # 参数防护：空点位 / 非法时刻。
        _, _, err_point = models.trace_candidates(target_point="", target_time=target_time)
        _, _, err_time = models.trace_candidates(target_point=target_point, target_time="not-a-time")
        check("空点位被拦截", err_point is not None)
        check("非法时刻被拦截", err_time is not None)

    print()
    if failures:
        print(f"共 {len(failures)} 项失败：{failures}")
        return 1
    print("全部溯源与排查场景测试通过。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:  # noqa: BLE001 - 测试脚本需要打印完整堆栈
        traceback.print_exc()
        raise SystemExit(2)
