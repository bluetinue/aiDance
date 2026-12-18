"""业务枚举：数据库与接口统一使用 value（英文编码），展示文案通过 label 获取。"""
from enum import Enum
from typing import Dict, Tuple


class LabeledEnum(str, Enum):
    """带中文文案的字符串枚举基类。"""

    @property
    def label(self) -> str:
        """中文展示文案。"""
        return _LABELS.get((type(self), self.value), self.value)

    def to_dict(self) -> Dict[str, str]:
        """转为 {"code", "label"}，供接口返回。"""
        return {"code": self.value, "label": self.label}


class UserRole(LabeledEnum):
    """用户角色。"""

    ADMIN = "admin"
    TEACHER = "teacher"
    STUDENT = "student"


class VideoSource(LabeledEnum):
    """视频来源。"""

    RECORD = "record"
    UPLOAD = "upload"


class DemoCheckStatus(LabeledEnum):
    """讲师示范检测状态。"""

    CHECKING = "checking"
    PASSED = "passed"
    FAILED = "failed"


class DemoCheckStage(LabeledEnum):
    """讲师示范检测阶段（13-11 四阶段）。"""

    UPLOAD = "upload"
    LIGHT = "light"
    PRESENCE = "presence"
    RESULT = "result"


class DemoFailReason(LabeledEnum):
    """讲师示范检测不合格原因。"""

    LOW_LIGHT = "low_light"
    NOT_IN_FRAME = "not_in_frame"
    FILE_CORRUPTED = "file_corrupted"
    DURATION_TOO_SHORT = "duration_too_short"


class SubmissionStatus(LabeledEnum):
    """学员练习提交处理状态。"""

    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class SubmissionStage(LabeledEnum):
    """学员提交处理阶段（13-06 四阶段）。"""

    UPLOAD = "upload"
    RECOGNIZE = "recognize"
    SCORE = "score"
    REPORT = "report"


class SubmissionFailReason(LabeledEnum):
    """学员提交处理失败原因。"""

    NETWORK_INTERRUPTED = "network_interrupted"
    FILE_CORRUPTED = "file_corrupted"
    INSUFFICIENT_SKELETON = "insufficient_skeleton"
    SERVICE_ERROR = "service_error"


class MaterialStatus(LabeledEnum):
    """讲师侧任务素材状态。"""

    PENDING_UPLOAD = "pending_upload"
    UPLOADED = "uploaded"


class CourseMaterialStatus(LabeledEnum):
    """讲师侧课程素材状态。"""

    PENDING = "pending"
    PARTIAL = "partial"
    PUBLISHED = "published"


class StudentTaskStatus(LabeledEnum):
    """学员侧任务状态。"""

    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    SUBMITTED = "submitted"
    REVIEWED = "reviewed"


class StudentCourseStatus(LabeledEnum):
    """学员侧课程状态。"""

    NOT_STARTED = "not_started"
    LEARNING = "learning"
    COMPLETED = "completed"


class JobType(LabeledEnum):
    """后台任务类型。"""

    DEMO_CHECK = "demo_check"
    PRACTICE_ANALYSIS = "practice_analysis"


class JobStatus(LabeledEnum):
    """后台任务状态。"""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ProblemType(LabeledEnum):
    """问题动作类型（实时纠错与改进报告共用）。"""

    ANGLE_DEVIATION = "angle_deviation"
    INSUFFICIENT_AMPLITUDE = "insufficient_amplitude"
    RHYTHM_FAST = "rhythm_fast"
    RHYTHM_SLOW = "rhythm_slow"
    UNSTABLE_BALANCE = "unstable_balance"


class Severity(LabeledEnum):
    """问题严重程度。"""

    SEVERE = "severe"
    MODERATE = "moderate"
    MINOR = "minor"

    @property
    def rank(self) -> int:
        """排序权重，越小越严重。"""
        return {"severe": 0, "moderate": 1, "minor": 2}[self.value]


class NotificationType(LabeledEnum):
    """站内消息业务类型。"""

    REPORT_READY = "report_ready"
    ANALYSIS_FAILED = "analysis_failed"
    DEMO_PUBLISHED = "demo_published"
    DEMO_REJECTED = "demo_rejected"


_LABEL_PAIRS = (
    (UserRole.ADMIN, "管理员"),
    (UserRole.TEACHER, "讲师"),
    (UserRole.STUDENT, "学员"),
    (VideoSource.RECORD, "现场录制"),
    (VideoSource.UPLOAD, "本地上传"),
    (DemoCheckStatus.CHECKING, "检测中"),
    (DemoCheckStatus.PASSED, "检测合格"),
    (DemoCheckStatus.FAILED, "检测不合格"),
    (DemoCheckStage.UPLOAD, "上传视频"),
    (DemoCheckStage.LIGHT, "检测光线"),
    (DemoCheckStage.PRESENCE, "检测动作出镜"),
    (DemoCheckStage.RESULT, "生成检测结果"),
    (DemoFailReason.LOW_LIGHT, "光线不足"),
    (DemoFailReason.NOT_IN_FRAME, "动作未完整出镜"),
    (DemoFailReason.FILE_CORRUPTED, "视频文件损坏"),
    (DemoFailReason.DURATION_TOO_SHORT, "时长不足"),
    (SubmissionStatus.PROCESSING, "处理中"),
    (SubmissionStatus.SUCCEEDED, "处理完成"),
    (SubmissionStatus.FAILED, "处理失败"),
    (SubmissionStage.UPLOAD, "上传视频"),
    (SubmissionStage.RECOGNIZE, "识别动作"),
    (SubmissionStage.SCORE, "生成评分"),
    (SubmissionStage.REPORT, "整理报告"),
    (SubmissionFailReason.NETWORK_INTERRUPTED, "网络中断"),
    (SubmissionFailReason.FILE_CORRUPTED, "视频文件损坏"),
    (SubmissionFailReason.INSUFFICIENT_SKELETON, "骨骼数据不足"),
    (SubmissionFailReason.SERVICE_ERROR, "分析服务异常"),
    (MaterialStatus.PENDING_UPLOAD, "待上传"),
    (MaterialStatus.UPLOADED, "已上传"),
    (CourseMaterialStatus.PENDING, "待上传"),
    (CourseMaterialStatus.PARTIAL, "部分上传"),
    (CourseMaterialStatus.PUBLISHED, "已发布"),
    (StudentTaskStatus.NOT_STARTED, "未开始"),
    (StudentTaskStatus.IN_PROGRESS, "进行中"),
    (StudentTaskStatus.SUBMITTED, "已提交"),
    (StudentTaskStatus.REVIEWED, "已批阅"),
    (StudentCourseStatus.NOT_STARTED, "未开始"),
    (StudentCourseStatus.LEARNING, "学习中"),
    (StudentCourseStatus.COMPLETED, "已完成"),
    (JobType.DEMO_CHECK, "示范检测"),
    (JobType.PRACTICE_ANALYSIS, "练习分析"),
    (JobStatus.PENDING, "排队中"),
    (JobStatus.RUNNING, "处理中"),
    (JobStatus.SUCCEEDED, "成功"),
    (JobStatus.FAILED, "失败"),
    (ProblemType.ANGLE_DEVIATION, "角度偏差"),
    (ProblemType.INSUFFICIENT_AMPLITUDE, "幅度不足"),
    (ProblemType.RHYTHM_FAST, "节奏偏快"),
    (ProblemType.RHYTHM_SLOW, "节奏偏慢"),
    (ProblemType.UNSTABLE_BALANCE, "重心不稳"),
    (Severity.SEVERE, "严重"),
    (Severity.MODERATE, "中等"),
    (Severity.MINOR, "轻微"),
    (NotificationType.REPORT_READY, "报告已生成"),
    (NotificationType.ANALYSIS_FAILED, "练习分析失败"),
    (NotificationType.DEMO_PUBLISHED, "示范已发布"),
    (NotificationType.DEMO_REJECTED, "示范检测不合格"),
)

# 不同枚举可能有相同 value（如 upload），必须按 (枚举类, value) 区分
_LABELS: Dict[Tuple[type, str], str] = {(type(m), m.value): text for m, text in _LABEL_PAIRS}
