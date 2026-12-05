"""过火评估归属定位与接手补报：领域错误。

业务规则冲突一律抛出 ``DomainError``，由应用入口注册的异常处理器
统一转成带错误码的 HTTP 响应；路由层不做任何归属判断
（与项目约定一致：状态流转只允许在服务层）。
"""
from __future__ import annotations

from typing import Any


class DomainError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "DOMAIN_ERROR",
        status_code: int = 400,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.extra = extra or {}
