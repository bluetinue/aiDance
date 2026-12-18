"""统一响应模型。"""
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.core.error_code import ErrorCode


class ResponseModel(BaseModel):
    """统一响应格式：{"code", "message", "data"}。"""

    code: int = Field(ErrorCode.SUCCESS, description="业务状态码，200 表示成功")
    message: str = Field("success", description="提示信息")
    data: Optional[Any] = Field(None, description="业务数据")

    @classmethod
    def success(cls, data: Any = None, message: str = "success") -> "ResponseModel":
        """
        构造成功响应。

        Args:
            data: 业务数据
            message: 提示信息

        Returns:
            ResponseModel 实例
        """
        return cls(code=ErrorCode.SUCCESS, message=message, data=data)

    @classmethod
    def failed(
        cls, message: str, code: int = ErrorCode.BAD_REQUEST, data: Any = None
    ) -> "ResponseModel":
        """
        构造失败响应。

        Args:
            message: 错误提示
            code: 业务错误码
            data: 附加数据

        Returns:
            ResponseModel 实例
        """
        return cls(code=int(code), message=message, data=data)
