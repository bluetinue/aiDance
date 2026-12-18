"""后台任务处理器：讲师示范检测（13-11）与学员练习分析（13-06）。"""
import logging
from datetime import datetime
from typing import Any, Dict, Optional

import numpy as np

from app.algorithms import capture_check as cc
from app.algorithms.companion_scorer import InsufficientSkeletonError, evaluate_practice
from app.algorithms.pose_extract import extract_poses, smooth_frames
from app.algorithms.pose_utils import landmarks_to_array
from app.algorithms.realtime_pose import to_template_landmarks
from app.algorithms.video_io import iter_frames, probe_video, scan_duration
from app.config.config import settings
from app.core.enums import (
    DemoCheckStage,
    DemoCheckStatus,
    DemoFailReason,
    JobType,
    NotificationType,
    SubmissionFailReason,
    SubmissionStage,
    SubmissionStatus,
)
from app.db.models.course import LearningTask
from app.db.models.demo_video import DemoVideo
from app.db.models.practice import EvaluationReport, PracticeSubmission
from app.db.session import session_scope
from app.service.notification_service import NotificationService
from app.storage.file_storage import get_storage
from app.workers.job_queue import job_queue

logger = logging.getLogger(__name__)

LIGHT_SAMPLE_FPS = 2.0


class DemoCheckHandler:
    """讲师示范检测：上传视频 → 检测光线 → 检测动作出镜 → 生成检测结果；合格即发布。"""

    def _set(self, demo_id: int, **values: Any) -> None:
        with session_scope() as db:
            demo = db.get(DemoVideo, demo_id)
            if demo is None:
                return
            if "checks" in values:
                values["checks"] = {**(demo.checks or {}), **values["checks"]}
            for k, v in values.items():
                setattr(demo, k, v)

    def _fail(self, demo_id: int, stage: DemoCheckStage, reason: DemoFailReason, detail: str,
              checks: Optional[Dict[str, Any]] = None) -> None:
        """检测不合格：删除视频文件（不保留、不发布），记录原因并通知讲师。"""
        with session_scope() as db:
            demo = db.get(DemoVideo, demo_id)
            if demo is None:
                return
            get_storage().delete(demo.video_key)
            demo.status = DemoCheckStatus.FAILED.value
            demo.stage = stage.value
            demo.failure_reason = reason.value
            demo.failure_detail = detail
            demo.video_key = None
            if checks:
                demo.checks = {**(demo.checks or {}), **checks}
            task = db.get(LearningTask, demo.task_id)
            NotificationService(db).notify(
                demo.uploader_id, NotificationType.DEMO_REJECTED, "示范视频检测不合格",
                f"任务「{task.name if task else ''}」的示范视频{reason.label}：{detail}",
                biz_id=demo.id, link=f"demo_video:{demo.id}", commit=False,
            )
        logger.info(f"示范检测不合格: demo_id={demo_id}, reason={reason.value}")

    def run(self, ref_id: int) -> None:
        """执行检测。"""
        with session_scope() as db:
            demo = db.get(DemoVideo, ref_id)
            if demo is None or demo.status != DemoCheckStatus.CHECKING.value:
                return
            task = db.get(LearningTask, demo.task_id)
            if task is None:
                return
            limit = float(task.demo_duration_sec)
            path = str(get_storage().local_path(demo.video_key)) if demo.video_key else ""

        # 1) 上传视频：能否解码
        self._set(ref_id, stage=DemoCheckStage.UPLOAD.value)
        probe = probe_video(path) if path else None
        if probe is None or not probe.readable:
            self._fail(ref_id, DemoCheckStage.UPLOAD, DemoFailReason.FILE_CORRUPTED, "视频无法解码，请重新录制或更换文件",
                       {"upload": {"passed": False}})
            return
        duration = scan_duration(path)
        self._set(ref_id, duration_sec=round(duration, 2), checks={"upload": {"passed": True}})

        # 2) 检测光线
        self._set(ref_id, stage=DemoCheckStage.LIGHT.value)
        values = [cc.frame_brightness(f) for _, f in iter_frames(path, LIGHT_SAMPLE_FPS, limit)]
        brightness = float(np.mean(values)) if values else 0.0
        light = {"passed": brightness >= settings.BRIGHTNESS_MIN, "brightness": round(brightness, 1),
                 "threshold": settings.BRIGHTNESS_MIN}
        if not light["passed"]:
            self._fail(ref_id, DemoCheckStage.LIGHT, DemoFailReason.LOW_LIGHT,
                       f"画面平均亮度 {brightness:.0f}，低于 {settings.BRIGHTNESS_MIN:.0f}", {"light": light})
            return
        self._set(ref_id, checks={"light": light})

        # 3) 检测动作出镜（同时提取标准骨架）
        self._set(ref_id, stage=DemoCheckStage.PRESENCE.value)
        poses = extract_poses(path, settings.ANALYSIS_FPS, limit)
        conf = settings.KEYPOINT_CONF_MIN
        n = max(poses.sampled, 1)
        person_ratio = sum(cc.body_in_frame(lm, conf) for _, lm in poses.samples) / n
        full_ratio = sum(cc.full_body_in_frame(lm, conf) for _, lm in poses.samples) / n
        presence = {
            "passed": person_ratio >= settings.PERSON_FRAME_RATIO_MIN and full_ratio >= settings.FULL_BODY_FRAME_RATIO_MIN,
            "person_ratio": round(person_ratio, 3),
            "full_body_ratio": round(full_ratio, 3),
        }
        if not presence["passed"]:
            self._fail(ref_id, DemoCheckStage.PRESENCE, DemoFailReason.NOT_IN_FRAME,
                       f"人体出镜帧 {person_ratio:.0%}、全身入镜帧 {full_ratio:.0%}，请保持全身完整入镜",
                       {"presence": presence})
            return
        self._set(ref_id, checks={"presence": presence})

        # 4) 生成检测结果：时长不足判定 + 保存标准骨架 + 发布
        self._set(ref_id, stage=DemoCheckStage.RESULT.value)
        required = limit * settings.DURATION_MIN_RATIO
        duration_check = {"passed": duration >= required, "duration": round(duration, 2),
                          "required": round(required, 2), "demo_duration": limit}
        if not duration_check["passed"]:
            self._fail(ref_id, DemoCheckStage.RESULT, DemoFailReason.DURATION_TOO_SHORT,
                       f"视频时长 {duration:.1f} 秒，短于示范时长 {limit:.0f} 秒的 {settings.DURATION_MIN_RATIO:.0%}",
                       {"duration": duration_check})
            return
        times, frames = poses.valid()
        if len(frames) < settings.MIN_SKELETON_FRAMES:
            self._fail(ref_id, DemoCheckStage.RESULT, DemoFailReason.NOT_IN_FRAME, "有效骨骼帧过少，请保持全身入镜",
                       {"duration": duration_check})
            return
        frames = smooth_frames(frames, settings.ANALYSIS_FPS)
        template = {
            "fps": settings.ANALYSIS_FPS,
            "aspect": round(poses.aspect, 4),
            "frame_count": len(frames),
            "frames": [{"t": t, "landmarks": to_template_landmarks(lm)} for t, lm in zip(times, frames, strict=True)],
        }
        storage = get_storage()
        template_key = storage.save_json("templates", template, name=f"demo_{ref_id}")
        self._publish(ref_id, template_key, duration_check)

    def _publish(self, demo_id: int, template_key: str, duration_check: Dict[str, Any]) -> None:
        """发布示范：同一任务已有已发布示范时不覆盖。"""
        with session_scope() as db:
            demo = db.get(DemoVideo, demo_id)
            task = db.get(LearningTask, demo.task_id) if demo else None
            if demo is None or task is None:
                get_storage().delete(template_key)
                return
            if task.published_demo_id and task.published_demo_id != demo.id:
                get_storage().delete(demo.video_key)
                get_storage().delete(template_key)
                demo.status = DemoCheckStatus.FAILED.value
                demo.failure_detail = "该任务已有已发布示范，不可覆盖"
                demo.video_key = None
                return
            demo.status = DemoCheckStatus.PASSED.value
            demo.template_key = template_key
            demo.published_at = datetime.now()
            demo.checks = {**(demo.checks or {}), "duration": duration_check}
            task.published_demo_id = demo.id
            NotificationService(db).notify(
                demo.uploader_id, NotificationType.DEMO_PUBLISHED, "示范视频已发布",
                f"任务「{task.name}」的示范视频检测合格，已同步到学员端",
                biz_id=demo.id, link=f"demo_video:{demo.id}", commit=False,
            )
        logger.info(f"示范已发布: demo_id={demo_id}")

    def on_give_up(self, ref_id: int, error: str) -> None:
        """多次异常后放弃：按视频损坏处理，允许讲师重录 / 重传。"""
        self._fail(ref_id, DemoCheckStage.RESULT, DemoFailReason.FILE_CORRUPTED, "检测服务异常，请重新上传")


class PracticeAnalysisHandler:
    """学员练习分析：上传视频 → 识别动作 → 生成评分 → 整理报告。"""

    def _stage(self, submission_id: int, stage: SubmissionStage) -> None:
        with session_scope() as db:
            sub = db.get(PracticeSubmission, submission_id)
            if sub is not None:
                sub.stage = stage.value

    def _fail(self, submission_id: int, reason: SubmissionFailReason) -> None:
        """处理失败：保留视频以便重试，通知学员。"""
        with session_scope() as db:
            sub = db.get(PracticeSubmission, submission_id)
            if sub is None or sub.status != SubmissionStatus.PROCESSING.value:
                return
            sub.status = SubmissionStatus.FAILED.value
            sub.failure_reason = reason.value
            sub.finished_at = datetime.now()
            task = db.get(LearningTask, sub.task_id)
            NotificationService(db).notify(
                sub.student_id, NotificationType.ANALYSIS_FAILED, "练习分析失败",
                f"任务「{task.name if task else ''}」的练习{reason.label}，可返回课程详情重新提交",
                biz_id=sub.id, link=f"submission:{sub.id}", commit=False,
            )
        logger.info(f"练习分析失败: submission_id={submission_id}, reason={reason.value}")

    def run(self, ref_id: int) -> None:
        """执行分析。"""
        with session_scope() as db:
            sub = db.get(PracticeSubmission, ref_id)
            if sub is None or sub.status != SubmissionStatus.PROCESSING.value:
                return
            task = db.get(LearningTask, sub.task_id)
            demo = db.get(DemoVideo, sub.demo_video_id)
            storage = get_storage()
            path = str(storage.local_path(sub.video_key)) if sub.video_key else ""
            limit = float(task.demo_duration_sec) if task else 0.0
            # 完成度以实际发布的示范时长为基准（任务时长只是录制上限）
            reference = min(limit, float(demo.duration_sec)) if demo and demo.duration_sec else limit
            template_key = demo.template_key if demo else None
            teacher_video = str(storage.local_path(demo.video_key)) if demo and demo.video_key else ""
        if limit <= 0 or not template_key:
            self._fail(ref_id, SubmissionFailReason.SERVICE_ERROR)
            return

        # 1) 上传视频
        self._stage(ref_id, SubmissionStage.UPLOAD)
        probe = probe_video(path) if path else None
        if probe is None or not probe.readable:
            self._fail(ref_id, SubmissionFailReason.FILE_CORRUPTED)
            return

        # 2) 识别动作
        self._stage(ref_id, SubmissionStage.RECOGNIZE)
        poses = extract_poses(path, settings.ANALYSIS_FPS, limit * 1.2 + 1.0)
        times, frames = poses.valid()
        if len(frames) < settings.MIN_SKELETON_FRAMES:
            self._fail(ref_id, SubmissionFailReason.INSUFFICIENT_SKELETON)
            return
        frames = smooth_frames(frames, settings.ANALYSIS_FPS)

        # 3) 生成评分
        self._stage(ref_id, SubmissionStage.SCORE)
        try:
            if settings.SCORING_ENGINE == "3d" and teacher_video:
                from app.algorithms.companion_scorer_3d import evaluate_practice_3d

                result = evaluate_practice_3d(path, teacher_video, reference)
            else:
                tpl = get_storage().load_json(template_key)
                result = evaluate_practice(
                    frames, times,
                    [landmarks_to_array(f["landmarks"]) for f in tpl["frames"]],
                    [float(f["t"]) for f in tpl["frames"]],
                    poses.aspect, float(tpl.get("aspect") or 0.0), poses.sampled, reference,
                )
        except InsufficientSkeletonError:
            self._fail(ref_id, SubmissionFailReason.INSUFFICIENT_SKELETON)
            return

        # 4) 整理报告
        self._stage(ref_id, SubmissionStage.REPORT)
        self._save_report(ref_id, result)

    def _save_report(self, submission_id: int, result: Dict[str, Any]) -> None:
        with session_scope() as db:
            sub = db.get(PracticeSubmission, submission_id)
            if sub is None or sub.status != SubmissionStatus.PROCESSING.value:
                return
            scores = result["scores"]
            report = EvaluationReport(
                submission_id=sub.id, task_id=sub.task_id, student_id=sub.student_id,
                total_score=result["total"], accuracy_score=scores["accuracy"], rhythm_score=scores["rhythm"],
                extension_score=scores["extension"], stability_score=scores["stability"],
                completion_ratio=result["completion"], sample_frames=result["sample_frames"],
                dimensions=result["dimensions"], problems=result["problems"], suggestions=result["suggestions"],
                engine=settings.SCORING_ENGINE,
            )
            db.add(report)
            sub.status = SubmissionStatus.SUCCEEDED.value
            sub.finished_at = datetime.now()
            db.flush()
            task = db.get(LearningTask, sub.task_id)
            NotificationService(db).notify(
                sub.student_id, NotificationType.REPORT_READY, "AI 改进报告已生成",
                f"任务「{task.name if task else ''}」得分 {result['total']}，可在学习任务中查看报告",
                biz_id=report.id, link=f"report:{report.id}", commit=False,
            )
        logger.info(f"报告已生成: submission_id={submission_id}, total={result['total']}")

    def on_give_up(self, ref_id: int, error: str) -> None:
        """多次异常后放弃：标记为分析服务异常。"""
        self._fail(ref_id, SubmissionFailReason.SERVICE_ERROR)


def register_handlers() -> None:
    """向任务队列注册全部处理器。"""
    job_queue.register(JobType.DEMO_CHECK, DemoCheckHandler())
    job_queue.register(JobType.PRACTICE_ANALYSIS, PracticeAnalysisHandler())
