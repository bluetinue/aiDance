"""学员练习相关请求模型。"""
from typing import Optional

from pydantic import BaseModel, Field


class PracticeSessionCreateRequest(BaseModel):
    """创建实时练习会话（13-03 倒计时结束进入 13-04 时调用）。"""

    task_id: int = Field(..., ge=1)
    aspect: Optional[float] = Field(None, gt=0, lt=10, description="学员画面宽高比")
