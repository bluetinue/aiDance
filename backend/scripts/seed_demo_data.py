"""演示数据：一键灌入 C101 / C102 / C103 三门伴学课程、讲师与学员账号（仅手动执行）。

用法（backend 目录下）：
    python -m scripts.seed_demo_data                 # 账号密码随机生成并打印
    python -m scripts.seed_demo_data --password xxx  # 指定统一演示密码
可重复执行：用户已存在则跳过，课程按编码、任务按序号更新。
"""
import argparse
import secrets
import sys
from typing import Any, Dict, List

from pydantic import ValidationError

from app.core.exceptions import BusinessException
from app.db.session import SessionLocal
from app.schemas.admin_schema import ImportRequest
from app.service.admin_service import AdminService
from app.utils.migration import upgrade_to_head


def _tasks(items: List[tuple]) -> List[Dict[str, Any]]:
    return [
        {"seq": i + 1, "name": name, "task_type": ttype, "difficulty": diff, "requirement": req, "demo_duration_sec": dur}
        for i, (name, ttype, diff, req, dur) in enumerate(items)
    ]


def build_payload(password: str) -> Dict[str, Any]:
    """组装演示数据。"""
    users = [
        {"username": "teacher_li", "display_name": "李老师", "role": "teacher"},
        {"username": "teacher_wang", "display_name": "王老师", "role": "teacher"},
        {"username": "student_chen", "display_name": "陈同学", "role": "student"},
        {"username": "student_zhao", "display_name": "赵同学", "role": "student"},
    ]
    courses = [
        {
            "code": "C101", "name": "少儿拉丁舞 · 恰恰基础", "dance_type": "拉丁舞", "difficulty": "入门",
            "description": "本课程面向少儿拉丁舞入门学员，围绕恰恰基础律动、时间步、方形步与手位表情展开，"
                           "每个学习任务均配有讲师示范，学员跟练提交后由 AI 自动生成改进报告。",
            "teacher_username": "teacher_li", "student_usernames": ["student_chen", "student_zhao"],
            "tasks": _tasks([
                ("恰恰原地律动基础", "基础动作", "入门", "跟随示范完成原地律动，注意膝盖放松、胯部自然摆动。", 60),
                ("恰恰时间步与重心转换", "组合动作", "入门", "完成左右时间步，重心随步伐转移，保持上身稳定。", 60),
                ("恰恰方形步组合", "组合动作", "进阶", "完成方形步四拍组合，步伐清晰、节奏准确。", 60),
                ("恰恰手位与表情管理", "表现力", "进阶", "配合基础步完成手位变化，注意手臂舒展与面部表情。", 45),
            ]),
        },
        {
            "code": "C102", "name": "中国舞身韵 · 基本手位组合", "dance_type": "中国舞", "difficulty": "入门",
            "description": "以中国古典舞身韵为基础，练习提沉、冲靠与基本手位组合，强调气息与身体协调。",
            "teacher_username": "teacher_wang", "student_usernames": ["student_chen"],
            "tasks": _tasks([
                ("提沉与呼吸", "基础动作", "入门", "配合呼吸完成提沉，保持上身挺拔、肩部放松。", 60),
                ("基本手位组合", "组合动作", "入门", "依次完成按掌、托掌、山膀等手位，动作连贯。", 60),
                ("冲靠含腆", "组合动作", "进阶", "完成冲靠含腆动作，体会身体的拧倾圆曲。", 45),
            ]),
        },
        {
            "code": "C103", "name": "街舞嘻哈 · 律动与定格", "dance_type": "街舞", "difficulty": "入门",
            "description": "从 Hiphop 基础律动出发，练习 Bounce、Rock 与定格动作，提升节奏感与身体控制。",
            "teacher_username": "teacher_li", "student_usernames": ["student_chen", "student_zhao"],
            "tasks": _tasks([
                ("Bounce 上下律动", "基础动作", "入门", "跟随节拍完成上下律动，膝盖弹性发力。", 60),
                ("Rock 前后律动", "基础动作", "入门", "完成前后律动，胸腔与胯部配合协调。", 60),
                ("律动接定格组合", "组合动作", "进阶", "律动八拍后接定格造型，定格时重心稳定。", 45),
            ]),
        },
    ]
    for u in users:
        u["password"] = password
    return {"users": users, "courses": courses}


def main() -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description="灌入舞蹈伴学演示数据")
    parser.add_argument("--password", help="演示账号统一密码（至少 8 位，含字母和数字），缺省随机生成")
    args = parser.parse_args()
    password = args.password or f"Demo{secrets.randbelow(10**6):06d}x"
    upgrade_to_head()
    db = SessionLocal()
    try:
        stats = AdminService(db).import_data(ImportRequest(**build_payload(password)))
    except (ValidationError, BusinessException) as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
    print(f"导入完成：{stats}")
    if stats["users_created"]:
        print(f"演示账号 teacher_li / teacher_wang / student_chen / student_zhao，密码：{password}")
    else:
        print("演示账号已存在，密码保持不变")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
