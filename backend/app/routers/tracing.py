"""溯源检索路由：按实际回算覆盖区与目标时刻查询已验证回算情景。

与通用模块列表的模糊检索分开，避免把发布时间、关键字命中误当成时空命中。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.schemas import PageResult
from app.services import service_for
from app.services.model_simulation import ModelSimulationService

router = APIRouter(prefix="/api/tracing", tags=["溯源检索"])


@router.get("/candidates", response_model=PageResult[dict])
def trace_candidates(
    target_point: str = Query(..., description="排查目标点位（网格单元编号）"),
    target_time: str = Query(..., description="污染目标时刻，ISO 8601"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = service_for("model_simulation")
    assert isinstance(service, ModelSimulationService)
    items, total, error = service.trace_candidates(
        target_point=target_point,
        target_time=target_time,
        page=page,
        size=size,
    )
    if error:
        raise HTTPException(status_code=422, detail=error)
    return PageResult(items=items, total=total, page=page, size=size)
