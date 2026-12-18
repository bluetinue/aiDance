"""服务配置：统一从环境变量 / .env 文件读取，禁止在代码中硬编码密钥。"""
from functools import lru_cache
from pathlib import Path
from typing import List, Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    """舞蹈伴学服务配置。"""

    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR / ".env", BACKEND_DIR / ".env.dev"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---------- 服务 ----------
    APP_NAME: str = Field("AI 舞蹈伴学服务", description="服务名称")
    APP_ENV: Literal["dev", "sit", "uat", "prod"] = Field("dev", description="运行环境")
    HOST: str = Field("0.0.0.0", description="监听地址")
    PORT: int = Field(8765, description="监听端口")
    CORS_ORIGINS: List[str] = Field(default_factory=lambda: ["*"], description="允许跨域的来源")

    # ---------- 存储 ----------
    DATA_DIR: Path = Field(PROJECT_DIR / "data", description="运行时数据根目录")
    DATABASE_URL: str = Field("", description="数据库连接串，留空使用 DATA_DIR/dance.db (SQLite)")
    DB_ECHO: bool = Field(False, description="是否打印 SQL")
    AUTO_MIGRATE: bool = Field(True, description="启动时自动执行 alembic upgrade head")
    UPLOAD_MAX_MB: int = Field(300, description="单个上传文件大小上限 (MB)")
    COVER_MAX_MB: int = Field(10, description="课程封面大小上限 (MB)")

    # ---------- 安全 ----------
    JWT_SECRET_KEY: SecretStr = Field(..., description="JWT 签名密钥")
    JWT_ALGORITHM: str = Field("HS256", description="JWT 签名算法")
    JWT_EXPIRE_MINUTES: int = Field(60 * 24, description="访问令牌有效期 (分钟)")
    BOOTSTRAP_ADMIN_USERNAME: str = Field("", description="首次启动自动创建的管理员账号")
    BOOTSTRAP_ADMIN_PASSWORD: SecretStr = Field(SecretStr(""), description="首次启动自动创建的管理员密码")

    # ---------- 异步任务 ----------
    WORKER_CONCURRENCY: int = Field(2, ge=1, le=8, description="后台分析线程数")
    WORKER_POLL_SECONDS: float = Field(2.0, description="任务队列轮询间隔 (秒)")
    JOB_MAX_ATTEMPTS: int = Field(3, ge=1, description="单个任务最大执行次数 (含首次)")

    # ---------- 评分 ----------
    SCORING_ENGINE: Literal["2d", "3d"] = Field("2d", description="正式报告评分引擎")
    ANALYSIS_FPS: float = Field(10.0, description="离线分析抽帧帧率")
    MIN_SKELETON_FRAMES: int = Field(10, description="骨骼数据有效帧下限")

    # ---------- 检测阈值 ----------
    BRIGHTNESS_MIN: float = Field(60.0, description="光线检测：平均亮度下限 (0~255)")
    PERSON_FRAME_RATIO_MIN: float = Field(0.7, description="动作出镜：检测到人体的帧占比下限")
    FULL_BODY_FRAME_RATIO_MIN: float = Field(0.6, description="动作出镜：全身关键点可见的帧占比下限")
    KEYPOINT_CONF_MIN: float = Field(0.3, description="关键点可见置信度下限")
    DURATION_MIN_RATIO: float = Field(0.5, description="时长不足：短于示范时长的比例阈值")

    # ---------- 实时练习 ----------
    PRACTICE_SESSION_TTL_SECONDS: int = Field(30 * 60, description="实时练习会话过期时间 (秒)")
    PRACTICE_SESSION_MAX: int = Field(64, description="内存中保留的最大实时会话数")
    CORRECTION_MIN_INTERVAL_SECONDS: float = Field(1.5, description="同类纠错消息最短间隔 (秒)")

    @property
    def database_url(self) -> str:
        """实际使用的数据库连接串。"""
        if self.DATABASE_URL:
            return self.DATABASE_URL
        return f"sqlite:///{(self.DATA_DIR / 'dance.db').as_posix()}"

    @property
    def companion_dir(self) -> Path:
        """伴学业务文件根目录（封面、示范、练习视频、骨架模板）。"""
        return self.DATA_DIR / "companion"

    @property
    def upload_max_bytes(self) -> int:
        """单个上传文件字节上限。"""
        return self.UPLOAD_MAX_MB * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """获取全局配置单例。"""
    return Settings()


settings = get_settings()
