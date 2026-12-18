"""命令行创建管理员账号。

用法（backend 目录下）：python -m scripts.create_admin --username admin
密码通过交互输入，不在命令行明文出现。
"""
import argparse
import getpass
import sys

from app.core.enums import UserRole
from app.db.session import SessionLocal
from app.schemas.admin_schema import UserCreateRequest
from app.service.admin_service import AdminService
from app.utils.migration import upgrade_to_head


def main() -> int:
    """入口。"""
    parser = argparse.ArgumentParser(description="创建管理员账号")
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name", default="平台管理员")
    args = parser.parse_args()
    password = getpass.getpass("请输入密码（至少 8 位，含字母和数字）：")
    upgrade_to_head()
    db = SessionLocal()
    try:
        req = UserCreateRequest(username=args.username, password=password,
                                display_name=args.display_name, role=UserRole.ADMIN)
        user = AdminService(db).create_user(req)
        print(f"已创建管理员：{user['username']} (id={user['id']})")
        return 0
    except ValueError as exc:
        print(f"创建失败：{exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
