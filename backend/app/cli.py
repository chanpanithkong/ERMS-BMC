"""First accounts of a new installation (SRS: secure bootstrap procedure).

    python -m app.cli create-first --role SYSADMIN --username admin --email admin@company.com --name "Full Name"
    python -m app.cli create-first --role OWNER    --username owner --email owner@company.com --name "Full Name"

Asks for the password. Works only while no active user holds the role; later accounts are created in the application.
"""
import argparse
import asyncio
import getpass
import sys
from sqlalchemy import func, or_, select

from app.core.database import AsyncSessionLocal, Base, engine
from app.core.exceptions import AppException
from app.models.auth import Role, User, UserPropertyAccess, UserRole
from app.models.org import Company
from app.services.common import audit
from app.services.seed import seed_initial_data
from app.services.user_service import set_password
import app.models  # noqa: F401


async def create_first(role_code: str, username: str, email: str, name: str, password: str) -> str:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as db:
        await seed_initial_data(db)
        role = (await db.execute(select(Role).where(Role.code == role_code))).scalar_one()
        held = (
            await db.execute(select(User.id).join(UserRole, UserRole.user_id == User.id)
                             .where(UserRole.role_id == role.id, UserRole.status == "ACTIVE", User.status == "ACTIVE"))
        ).first()
        if held:
            return f"An active {role_code} already exists. Create further accounts in the application."
        if (await db.execute(select(User.id).where(or_(func.lower(User.username) == username.lower(), func.lower(User.email) == email.lower())))).first():
            return "The username or e-mail is already in use."
        user = User(username=username, email=email, full_name_en=name, status="ACTIVE")
        db.add(user)
        await db.flush()
        try:
            await set_password(db, user, password)
        except AppException as exc:
            return exc.message
        db.add(UserRole(user_id=user.id, role_id=role.id, status="ACTIVE"))
        for company_id in (await db.execute(select(Company.id))).scalars():
            db.add(UserPropertyAccess(user_id=user.id, scope_type="COMPANY", scope_id=company_id))
        await audit(db, None, "user.bootstrap_created", "User", user.id, new={"username": username, "role": role_code})
        await db.commit()
        return ""


def main() -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-first", help="create the first System Administrator or Business Owner")
    p.add_argument("--role", choices=["SYSADMIN", "OWNER"], required=True)
    p.add_argument("--username", required=True)
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    a = parser.parse_args()
    password = getpass.getpass("Password (at least 12 characters): ")
    if password != getpass.getpass("Repeat password: "):
        print("The passwords do not match.")
        return 1
    problem = asyncio.run(create_first(a.role, a.username, a.email, a.name, password))
    print(problem or f"{a.role} account '{a.username}' created. You can sign in now.")
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
