"""命令行：对「示范视频 + 学员视频」跑一次 3D 精评。

用法：
    python scripts/compare_dance.py teacher.mp4 student.mp4 --name "恰恰基础"
"""
import argparse
import json
import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from app.algorithms import scorer3d  # noqa: E402
from app.algorithms.pose3d import analyze_video, engine_status  # noqa: E402
from app.storage import legacy_store as storage  # noqa: E402


def main():
    """入口：分析两个视频、打印摘要，可选写入报告库。"""
    parser = argparse.ArgumentParser(description="3D 舞蹈动作对比评估")
    parser.add_argument("teacher", help="示范视频路径")
    parser.add_argument("student", help="学员视频路径")
    parser.add_argument("--name", default="3D 精评", help="报告名称")
    parser.add_argument("--fps", type=float, default=30.0, help="采样帧率")
    parser.add_argument("--max-seconds", type=float, default=90.0, help="最大分析时长")
    parser.add_argument("--save", action="store_true", help="写入 data/reports")
    parser.add_argument("--dump", help="把逐帧角度导出为 JSON 的路径")
    args = parser.parse_args()

    print("引擎：", json.dumps(engine_status(), ensure_ascii=False))
    teacher = analyze_video(args.teacher, target_fps=args.fps, max_seconds=args.max_seconds)
    print(f"示范：{teacher['frame_count']} 帧 / {teacher['duration']:.1f}s，"
          f"耗时 {teacher['timing']['total']:.1f}s")
    student = analyze_video(args.student, target_fps=args.fps, max_seconds=args.max_seconds)
    print(f"学员：{student['frame_count']} 帧 / {student['duration']:.1f}s，"
          f"耗时 {student['timing']['total']:.1f}s")

    engine = engine_status()
    engine.update({"pose2d": "RTMPose-x", "pose3d": "MotionBERT"})
    result = scorer3d.evaluate_3d(student, teacher, engine=engine)

    print(f"\n总分 {result['total']}（{result['grade']}）")
    print("维度：", result["dims"])
    print("部位：", result.get("part_scores", {}))
    print("关节平均误差：", result["joint_errors"])
    print("\n纠错清单：")
    for item in result["corrections"]:
        print(f"  - [{item['start']:.1f}-{item['end']:.1f}s] {item['joint']} "
              f"{item['direction']} {item['peak_deg']:.0f}°：{item['advice']}")
    print("\n建议：")
    for s in result["suggestions"]:
        print("  -", s)

    if args.save:
        rid = storage.save_report("cli", args.name, result)
        print(f"\n已保存报告：{rid}")

    if args.dump:
        with open(args.dump, "w", encoding="utf-8") as f:
            json.dump({
                "teacher": {
                    "times": teacher["times"].tolist(),
                    "angles_deg": (teacher["angles"] * 180 / 3.141592653589793).tolist(),
                },
                "student": {
                    "times": student["times"].tolist(),
                    "angles_deg": (student["angles"] * 180 / 3.141592653589793).tolist(),
                },
                "result": result,
            }, f, ensure_ascii=False)
        print(f"逐帧角度已导出：{args.dump}")


if __name__ == "__main__":
    main()
