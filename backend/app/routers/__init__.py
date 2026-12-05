"""业务路由汇总。

顺序很重要：``burn_attribution`` 拥有多段固定前缀路径，必须在通用资源路由
``resource``（``/api/{module}/{entry_id}``）之前注册，否则
``/api/burn-attribution/candidates`` 会先被通用路由按 entry_id=int 拦截。
"""
from __future__ import annotations

from app.routers import burn_attribution, dashboard, resource

ROUTERS = [dashboard, burn_attribution, resource]
