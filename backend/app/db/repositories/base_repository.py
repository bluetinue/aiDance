"""通用仓储基类。"""
from typing import Any, Dict, Generic, List, Optional, Sequence, Type, TypeVar

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """封装单表增删改查，具体仓储在此基础上扩展业务查询。"""

    def __init__(self, model: Type[ModelT], db: Session) -> None:
        self.model = model
        self.db = db

    def get(self, obj_id: int) -> Optional[ModelT]:
        """按主键查询。"""
        return self.db.get(self.model, obj_id)

    def list(self, offset: int = 0, limit: int = 100, **filters: Any) -> List[ModelT]:
        """
        按等值条件分页查询。

        Args:
            offset: 偏移量
            limit: 条数上限
            **filters: 字段等值过滤

        Returns:
            模型列表
        """
        stmt = select(self.model).filter_by(**filters).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).unique().all())

    def count(self, **filters: Any) -> int:
        """按等值条件计数。"""
        stmt = select(func.count()).select_from(self.model).filter_by(**filters)
        return int(self.db.scalar(stmt) or 0)

    def create(self, obj: ModelT, commit: bool = True) -> ModelT:
        """
        新增记录。

        Args:
            obj: 待保存的模型实例
            commit: 是否立即提交

        Returns:
            已保存的模型实例
        """
        self.db.add(obj)
        if commit:
            self.db.commit()
            self.db.refresh(obj)
        else:
            self.db.flush()
        return obj

    def update(self, obj: ModelT, values: Dict[str, Any], commit: bool = True) -> ModelT:
        """
        更新记录字段。

        Args:
            obj: 模型实例
            values: 待更新字段
            commit: 是否立即提交

        Returns:
            更新后的模型实例
        """
        for key, value in values.items():
            setattr(obj, key, value)
        if commit:
            self.db.commit()
            self.db.refresh(obj)
        else:
            self.db.flush()
        return obj

    def delete(self, obj: ModelT, commit: bool = True) -> None:
        """删除记录。"""
        self.db.delete(obj)
        if commit:
            self.db.commit()

    def get_many(self, ids: Sequence[int]) -> List[ModelT]:
        """按主键批量查询。"""
        if not ids:
            return []
        stmt = select(self.model).where(self.model.id.in_(list(ids)))
        return list(self.db.scalars(stmt).unique().all())
