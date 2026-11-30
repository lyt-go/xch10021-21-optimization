"""业务路由汇总：溯源等固定路径先注册，通用模块资源路由兜底。"""
from __future__ import annotations

from app.routers import resource, tracing

# tracing 含 /api/tracing 固定路径，必须放在 /api/{module} 动态路由之前。
ROUTERS = [tracing, resource]
