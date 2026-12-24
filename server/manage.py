#!/usr/bin/env python3
"""Administrative CLI for the Leetsinua Study backend."""
from __future__ import annotations

import getpass
import importlib
import os
import secrets
import sys

ENV_FILE = os.environ.get("STUDY_ENV_FILE", "/etc/study-web/app.env")
app = None


def load_env(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            os.environ.setdefault(key, value)


def load_application() -> None:
    global app
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    app = importlib.import_module("app")


def drop_privileges() -> None:
    if os.geteuid() != 0:
        return
    try:
        import pwd

        account = pwd.getpwnam("www-data")
    except KeyError:
        return
    os.setgroups([])
    os.setgid(account.pw_gid)
    os.setuid(account.pw_uid)


def usage() -> None:
    print(
        """Usage: manage.py <command> [args]

Commands:
  has-teacher                     Exit 0 if a teacher account exists
  init-teacher                    Create the first teacher account if absent
  list-users                      List teacher and student accounts
  rename-user <old> <new>         Rename an account and revoke its sessions
  set-password <username>         Set a new password and revoke all sessions
  list-submissions [status]       List recent submissions
"""
    )


def read_password(label: str, env_name: str) -> tuple[str, bool]:
    """Return (password, generated). Uses env first, then an interactive prompt."""
    value = os.environ.get(env_name, "")
    if value:
        return app.validate_password(value), False
    if sys.stdin.isatty():
        first = getpass.getpass(f"{label}: ")
        second = getpass.getpass("再次输入: ")
        if first != second:
            raise SystemExit("两次输入的密码不一致")
        return app.validate_password(first), False
    return app.generate_password(), True


def cmd_has_teacher() -> None:
    with app.database() as connection:
        row = connection.execute(
            "SELECT username FROM users WHERE role = 'teacher' ORDER BY id LIMIT 1"
        ).fetchone()
    if row is None:
        print("no teacher")
        raise SystemExit(1)
    print(f"teacher exists: {row['username']}")


def cmd_init_teacher() -> None:
    with app.database() as connection:
        existing = connection.execute(
            "SELECT username FROM users WHERE role = 'teacher' ORDER BY id LIMIT 1"
        ).fetchone()
        if existing:
            print(f"teacher already exists: {existing['username']}")
            return

        username = os.environ.get("TEACHER_USERNAME", "").strip()
        if not username:
            username = "tutor_" + secrets.token_hex(3)
        username = app.validate_username(username)
        display_name = app.validate_display_name(
            os.environ.get("TEACHER_DISPLAY_NAME", "老师")
        )
        password, generated = read_password(
            "设置老师登录密码（至少 8 位）", "TEACHER_PASSWORD"
        )
        now = app.now_iso()
        connection.execute(
            """
            INSERT INTO users
                (username, display_name, password_hash, role, teacher_id,
                 active, created_at, updated_at)
            VALUES (?, ?, ?, 'teacher', NULL, 1, ?, ?)
            """,
            (
                username,
                display_name,
                app.hash_password(password),
                now,
                now,
            ),
        )
        print(f"created teacher username={username} display_name={display_name}")
        if generated:
            print(f"password={password}")


def cmd_list_users() -> None:
    with app.database() as connection:
        rows = connection.execute(
            """
            SELECT u.*,
                (SELECT COUNT(*) FROM submissions s WHERE s.student_id = u.id) AS submission_count
            FROM users u
            ORDER BY (u.role = 'teacher') DESC, u.id
            """
        ).fetchall()
    if not rows:
        print("(no users)")
        return
    for row in rows:
        print(
            f"{row['id']:>4}  {row['role']:<7}  {row['username']:<24}  "
            f"{row['display_name']}  submissions={row['submission_count']}  "
            f"active={bool(row['active'])}  approval={row['approval_status']}  "
            f"created={row['created_at']}"
        )


def cmd_set_password(username: str) -> None:
    username = app.validate_username(username)
    with app.database() as connection:
        row = connection.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()
        if row is None:
            raise SystemExit(f"user not found: {username}")
        password, generated = read_password(
            f"为 {username} 设置新密码（至少 8 位）", "NEW_PASSWORD"
        )
        connection.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (app.hash_password(password), app.now_iso(), row["id"]),
        )
        connection.execute(
            "DELETE FROM sessions WHERE user_id = ?", (row["id"],)
        )
    print(f"password updated for {username}")
    if generated:
        print(f"password={password}")


def cmd_rename_user(old_username: str, new_username: str) -> None:
    old_username = app.validate_username(old_username)
    new_username = app.validate_username(new_username)
    if old_username.lower() == new_username.lower():
        raise SystemExit("old and new usernames are the same")
    with app.database() as connection:
        row = connection.execute(
            "SELECT id FROM users WHERE username = ?", (old_username,)
        ).fetchone()
        if row is None:
            raise SystemExit(f"user not found: {old_username}")
        taken = connection.execute(
            "SELECT 1 FROM users WHERE username = ?", (new_username,)
        ).fetchone()
        if taken is not None:
            raise SystemExit(f"username already exists: {new_username}")
        connection.execute(
            "UPDATE users SET username = ?, updated_at = ? WHERE id = ?",
            (new_username, app.now_iso(), row["id"]),
        )
        connection.execute(
            "DELETE FROM sessions WHERE user_id = ?", (row["id"],)
        )
    print(f"renamed {old_username} -> {new_username}; sessions revoked")


def cmd_list_submissions(status: str | None) -> None:
    with app.database() as connection:
        if status:
            rows = connection.execute(
                """
                SELECT s.id, s.status, s.created_at, u.username AS student
                FROM submissions s JOIN users u ON u.id = s.student_id
                WHERE s.status = ?
                ORDER BY s.created_at DESC LIMIT 100
                """,
                (status,),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT s.id, s.status, s.created_at, u.username AS student
                FROM submissions s JOIN users u ON u.id = s.student_id
                ORDER BY s.created_at DESC LIMIT 100
                """
            ).fetchall()
    if not rows:
        print("(no submissions)")
        return
    for row in rows:
        print(
            f"{row['id']}  {row['status']:<14}  {row['created_at']}  {row['student']}"
        )


def main() -> None:
    load_env(ENV_FILE)
    load_application()
    drop_privileges()
    app.init_db()
    if len(sys.argv) < 2:
        usage()
        raise SystemExit(2)
    command = sys.argv[1]
    if command == "has-teacher":
        cmd_has_teacher()
    elif command == "init-teacher":
        cmd_init_teacher()
    elif command == "list-users":
        cmd_list_users()
    elif command == "set-password":
        if len(sys.argv) != 3:
            usage()
            raise SystemExit(2)
        cmd_set_password(sys.argv[2])
    elif command == "rename-user":
        if len(sys.argv) != 4:
            usage()
            raise SystemExit(2)
        cmd_rename_user(sys.argv[2], sys.argv[3])
    elif command == "list-submissions":
        cmd_list_submissions(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        usage()
        raise SystemExit(2)


if __name__ == "__main__":
    main()
