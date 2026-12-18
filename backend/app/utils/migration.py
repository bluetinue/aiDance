"""启动时执行数据库迁移。"""
import logging

from alembic import command
from alembic.config import Config

from app.config.config import BACKEND_DIR

logger = logging.getLogger(__name__)


def upgrade_to_head() -> None:
    """执行 alembic upgrade head。"""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["skip_logging"] = True
    command.upgrade(cfg, "head")
    logger.info("数据库迁移已是最新版本")
