"""溯源链路 HTTP 冒烟测试：通过真实 uvicorn 端口验证路由与 context 透传。

用法：
    # 自包含：自动用临时数据库起一个临时服务，跑完即关，可重复执行
    python -I tests/http_smoke_traceability.py
    # 或对已启动的服务执行
    python -I tests/http_smoke_traceability.py http://127.0.0.1:8000
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def call(method: str, base: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        base + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def action(base: str, module: str, entry_id: int, name: str, context: dict | None = None) -> dict:
    status, payload = call(
        "POST", base, f"/api/{module}/{entry_id}/actions",
        {"action": name, "context": context or {}})
    assert status == 200, payload
    return payload


def _start_temp_server() -> tuple[str, object]:
    """在后台线程里用临时数据库启动 uvicorn，返回 (base, server)。"""
    import uvicorn

    backend_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(backend_root))
    tmp_dir = tempfile.mkdtemp(prefix="trace-smoke-")
    os.environ["WORKBENCH_DB"] = str(Path(tmp_dir) / "smoke.sqlite3")
    from app.main import app  # 导入须在设置 WORKBENCH_DB 之后

    config = uvicorn.Config(app, host="127.0.0.1", port=8023, log_level="error")
    server = uvicorn.Server(config)
    config.load()
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = "http://127.0.0.1:8023"
    # server.started 在应用成功启动后置位；同时检测线程是否已异常退出。
    for _ in range(100):
        if server.started:
            break
        if not thread.is_alive():
            raise RuntimeError("临时 uvicorn 服务启动失败")
        thread.join(0.1)
    if not server.started:
        raise RuntimeError("临时 uvicorn 服务等待启动超时")
    return base, server


def main(base: str) -> int:
    failures: list[str] = []

    def check(name: str, condition: bool, detail: object = "") -> None:
        print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" -> {detail}" if detail else ""))
        if not condition:
            failures.append(name)

    point, moment = "G-101", "2026-11-20T08:00:00"
    query = urllib.parse.urlencode({"target_point": point, "target_time": moment})
    status, payload = call("GET", base, f"/api/tracing/candidates?{query}")
    check("候选接口 200", status == 200, status)
    ids = [row["id"] for row in payload["items"]]
    check("时空命中 id=1/2", ids == [1, 2], ids)
    check("分页 total=2", payload["total"] == 2, payload["total"])

    # 分页参数透传。
    q2 = urllib.parse.urlencode({"target_point": point, "target_time": moment, "size": 1, "page": 2})
    _, page2 = call("GET", base, f"/api/tracing/candidates?{q2}")
    check("第二页返回 id=2", [r["id"] for r in page2["items"]] == [2], page2["items"])

    # 参数防护。
    bad = urllib.parse.urlencode({"target_point": "", "target_time": moment})
    status_bad, _ = call("GET", base, f"/api/tracing/candidates?{bad}")
    check("空点位返回 422", status_bad == 422, status_bad)
    bad2 = urllib.parse.urlencode({"target_point": point, "target_time": "bad"})
    status_bad2, _ = call("GET", base, f"/api/tracing/candidates?{bad2}")
    check("非法时刻返回 422", status_bad2 == 422, status_bad2)

    # 固定路径优先于 /api/{module} 动态路由。
    status_health, health = call("GET", base, "/api/health")
    check("health 未被动态路由抢占", status_health == 200 and health["ok"] is True)

    # 领用与提交。
    action(base, "pollution_source", 1, "开始排查")
    refused = action(base, "pollution_source", 1, "领用情景",
                     {"模拟记录id": 3, "目标点位": point, "目标时刻": moment})
    check("未验证场次 HTTP 层被拒绝", refused["ok"] is False and "未验证" in refused["message"])
    adopted = action(base, "pollution_source", 1, "领用情景",
                     {"模拟记录id": 1, "目标点位": point, "目标时刻": moment})
    check("领用成功且带派生依据状态",
          adopted["ok"] and adopted["entry"]["依据状态"] == "有效", adopted.get("entry"))
    submitted = action(base, "pollution_source", 1, "提交结果")
    check("提交冻结快照",
          submitted["entry"]["提交时依据快照"]["实际采用时段"]["开始"] == "2026-11-20T00:00:00")

    # 验证员更正边界。
    corrected = action(base, "model_simulation", 1, "更正覆盖边界",
                       {"覆盖点位": ["G-102", "G-103"]})
    check("边界更正成功", corrected["ok"] and "G-101" not in corrected["entry"]["覆盖点位"])

    # 排查入口回查。
    _, case = call("GET", base, "/api/pollution_source/1")
    check("入口回查为需重新确认", case["依据状态"] == "需重新确认", case["依据状态"])
    check("入口给出重新确认提示", "重新确认取证点" in case["提示"], case["提示"])
    confirm_refused = action(base, "pollution_source", 1, "确认来源")
    check("失效依据禁止确认来源", confirm_refused["ok"] is False)

    # 补报并验证新场次。
    status_create, created = call("POST", base, "/api/model_simulation", {"values": {
        "模拟主题": "A排污口补报回算",
        "模型类型": "拉格朗日粒子扩散模型",
        "输入参数": "扩散系数0.80；阈值条件=浓度3倍背景值（补报）",
        "监测站点": "ST-A排污口",
        "阈值条件": "浓度3倍背景值（补报）",
        "覆盖点位": "G-101,G-102",
        "覆盖开始时间": "2026-11-20T00:00:00",
        "覆盖结束时间": "2026-11-21T00:00:00",
        "发布时间": "2026-11-30T12:30:00",
    }})
    check("字符串覆盖点位登记被规整为列表",
          status_create == 200 and created["entry"]["覆盖点位"] == ["G-101", "G-102"],
          created.get("entry", {}).get("覆盖点位"))
    new_id = created["entry"]["id"]
    action(base, "model_simulation", new_id, "开始模拟")
    action(base, "model_simulation", new_id, "提交结果")
    verified = action(base, "model_simulation", new_id, "验证结果")
    check("补报场次验证通过", verified["entry"]["status"] == "已验证")

    _, payload_after = call("GET", base, f"/api/tracing/candidates?{query}")
    ids_after = [row["id"] for row in payload_after["items"]]
    check("原场次退出、补报场次进入", 1 not in ids_after and new_id in ids_after, ids_after)

    readopted = action(base, "pollution_source", 1, "领用情景",
                       {"模拟记录id": new_id, "目标点位": point, "目标时刻": moment})
    check("重新领用恢复有效", readopted["entry"]["依据状态"] == "有效")
    confirmed = action(base, "pollution_source", 1, "确认来源")
    check("确认来源成功", confirmed["entry"]["status"] == "已确认")

    # 通用列表仍可用且带派生字段。
    _, listed = call("GET", base, "/api/pollution_source?size=20")
    first = next(row for row in listed["items"] if row["id"] == 1)
    check("列表派生依据状态", first["依据状态"] == "有效" and first["可确认来源"] is True)

    print()
    if failures:
        print(f"共 {len(failures)} 项失败：{failures}")
        return 1
    print("HTTP 冒烟测试全部通过。")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit(main(sys.argv[1]))
    base_url, temp_server = _start_temp_server()
    try:
        raise SystemExit(main(base_url))
    finally:
        temp_server.should_exit = True
