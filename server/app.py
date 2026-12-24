#!/usr/bin/env python3
"""Leetsinua Study: a small one-to-one tutoring site.

Students upload a photo of a question. AI prepares a draft answer, classification
and practice variants. The tutor reviews and publishes the final version.

Runtime dependency: Python 3 standard library only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

APP_ENV = os.environ.get("APP_ENV", "production").strip().lower()
BIND_HOST = os.environ.get("BIND_HOST", "127.0.0.1")
BIND_PORT = int(os.environ.get("BIND_PORT", "3091"))
APP_ORIGIN = os.environ.get("APP_ORIGIN", "https://study.leetsinua.cn").rstrip("/")
ALLOWED_ORIGINS = {
    origin.strip().rstrip("/")
    for origin in os.environ.get("ALLOWED_ORIGINS", APP_ORIGIN).split(",")
    if origin.strip()
}
DB_PATH = os.environ.get("DB_PATH", "/var/lib/study-web/app.db")
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/var/lib/study-web/uploads")
VIDEO_DIR = os.environ.get("VIDEO_DIR", "/var/lib/study-web/videos")
PAGES_DIR = os.environ.get("PAGES_DIR", "/opt/study-web/pages")
STATIC_DIR = os.environ.get("STATIC_DIR", "/opt/study-web/static")
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}
COOKIE_NAME = "study_session"
SESSION_TTL_DAYS = int(os.environ.get("SESSION_TTL_DAYS", "30"))
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(8 * 1024 * 1024)))
MAX_VIDEO_BYTES = int(
    os.environ.get("MAX_VIDEO_BYTES", str(300 * 1024 * 1024))
)
MAX_STUDENT_NOTE = int(os.environ.get("MAX_STUDENT_NOTE", "1000"))
MAX_TEACHER_COMMENT = int(os.environ.get("MAX_TEACHER_COMMENT", "2000"))
MAX_REGISTRATION_NOTE = int(os.environ.get("MAX_REGISTRATION_NOTE", "500"))
MAX_VIDEO_TITLE = 120
MAX_VIDEO_DESCRIPTION = 2000
MAX_VIDEO_FILENAME = 200

# DeepSeek's vision-capable model. v4-pro currently rejects image inputs, so
# the image path is intentionally based on the flash model.
AI_KEY = (
    os.environ.get("DEEPSEEK_API_KEY", "").strip()
    or os.environ.get("AI_API_KEY", "").strip()
)
AI_BASE_URL = os.environ.get("AI_BASE_URL", "https://api.deepseek.com").rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "deepseek-flash").strip() or "deepseek-flash"
AI_TIMEOUT_SECONDS = int(os.environ.get("AI_TIMEOUT_SECONDS", "240"))
AI_MAX_OUTPUT_TOKENS = int(os.environ.get("AI_MAX_OUTPUT_TOKENS", "4096"))
AI_MAX_ATTEMPTS = max(1, int(os.environ.get("AI_MAX_ATTEMPTS", "2")))
AI_WORKERS = max(1, min(4, int(os.environ.get("AI_WORKERS", "1"))))

ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
USERNAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,31}$")
VIDEO_MIME_EXTENSIONS = {
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/quicktime": "mov",
    "video/x-m4v": "m4v",
}

CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('teacher', 'student')),
    teacher_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    active INTEGER NOT NULL DEFAULT 1,
    approval_status TEXT NOT NULL DEFAULT 'approved',
    registration_note TEXT NOT NULL DEFAULT '',
    approved_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_users_teacher ON users(teacher_id, role);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);

CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    image_file TEXT NOT NULL,
    image_mime TEXT NOT NULL,
    student_note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    ai_json TEXT,
    final_json TEXT,
    teacher_comment TEXT NOT NULL DEFAULT '',
    ai_error TEXT,
    model TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    reviewed_at TEXT,
    reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_submissions_teacher_status
    ON submissions(teacher_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_submissions_student
    ON submissions(student_id, created_at);

CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    student_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    submission_id TEXT REFERENCES submissions(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    stored_name TEXT NOT NULL,
    original_name TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL,
    size INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_videos_teacher
    ON videos(teacher_id, created_at);
CREATE INDEX IF NOT EXISTS idx_videos_student
    ON videos(student_id, created_at);
CREATE INDEX IF NOT EXISTS idx_videos_submission
    ON videos(submission_id);
"""

AI_SYSTEM_PROMPT = """你是一名中国中小学的一对一家教老师，擅长识别题目、判断知识点、分步讲解，并设计举一反三练习。
你会看到学生上传的题目图片，可能还有学生补充说明。请完成：
1. 识别题目：尽量完整保留题干、数字、单位、符号和条件；数学表达式、方程、分式、根式、幂和几何符号请用 LaTeX 表示并用 $...$ 包裹。
2. 分类题目：判断学科、年级、知识点（1-6 个）、难度（1-5）以及易错点/错因。
3. 解题：给出经过验算的标准答案和分步骤讲解，不跳步，不编造题目中没有的信息；解答中的数学表达式也请用 LaTeX 并用 $...$ 包裹。
4. 举一反三：设计 3 道与原题同知识点的变式题，难度递进，附答案和简要解析。
5. 若学生补充说明中包含学生的作答或思路，请在判断错因时参考它。
6. 若图片看不清，在 uncertainty 中说明不确定之处，但仍完成可判断的部分。
7. 即使题目是英文或其他语言，也请用中文讲解，公式保留原样。

只输出一个 JSON 对象，不要输出 Markdown 代码块、前言或后记。JSON 结构如下：
{
  "recognized_text": "完整题目文本",
  "subject": "数学",
  "grade": "初中一年级",
  "knowledge_points": ["一元一次方程", "移项"],
  "difficulty": 2,
  "error_type": "常见错误类型或易错点",
  "final_answer": "最终答案",
  "solution": "分步解答，用换行分隔步骤",
  "variants": [
    {"question": "变式题1", "answer": "答案", "explanation": "简要解析"},
    {"question": "变式题2", "answer": "答案", "explanation": "简要解析"},
    {"question": "变式题3", "answer": "答案", "explanation": "简要解析"}
  ],
  "uncertainty": "看不清或不确定的地方；没有则留空"
}"""

# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class AIError(Exception):
    pass


def log(message: str) -> None:
    print(f"[{now_iso()}] {message}", flush=True)


def now_ts() -> int:
    return int(time.time())


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime(ISO_FORMAT)


def clean_text(value, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = "".join(
        ch for ch in value if ch in "\n\t" or ord(ch) >= 32
    ).strip()
    if len(value) > limit:
        value = value[:limit]
    return value


def decode_header_text(value, limit: int) -> str:
    if not value:
        return ""
    if len(value) > 16 * 1024:
        raise HttpError(400, "视频信息过长")
    padded = value.strip() + "=" * (-len(value.strip()) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        text = raw.decode("utf-8")
    except Exception:
        raise HttpError(400, "视频信息编码无效")
    return clean_text(text, limit)


def clamp_difficulty(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 3
    return max(1, min(5, number))


def normalize_knowledge_points(value) -> list[str]:
    if isinstance(value, str):
        parts = re.split(r"[,，、;；]+", value)
    elif isinstance(value, list):
        parts = value
    else:
        parts = []
    result: list[str] = []
    for part in parts:
        text = clean_text(part, 60)
        if text and text not in result:
            result.append(text)
        if len(result) >= 10:
            break
    return result


def normalize_variants(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    result: list[dict] = []
    for item in value[:8]:
        if not isinstance(item, dict):
            continue
        question = clean_text(item.get("question"), 4000)
        answer = clean_text(item.get("answer"), 4000)
        explanation = clean_text(item.get("explanation"), 8000)
        if not (question or answer or explanation):
            continue
        variant = {
            "question": question,
            "answer": answer,
            "explanation": explanation,
        }
        if "difficulty" in item:
            variant["difficulty"] = clamp_difficulty(item.get("difficulty"))
        result.append(variant)
    return result


def normalize_content(value, *, require_core: bool = False) -> dict:
    if not isinstance(value, dict):
        raise HttpError(400, "题目内容格式不正确")
    recognized = clean_text(
        value.get("recognized_text", value.get("question", "")), 14000
    )
    solution = clean_text(value.get("solution"), 24000)
    if not solution and isinstance(value.get("solution_steps"), list):
        steps = [
            clean_text(step, 3000)
            for step in value.get("solution_steps", [])
            if clean_text(step, 3000)
        ]
        solution = "\n".join(
            f"{index}. {step}" for index, step in enumerate(steps, 1)
        )
    content = {
        "recognized_text": recognized,
        "subject": clean_text(value.get("subject"), 60),
        "grade": clean_text(value.get("grade"), 60),
        "knowledge_points": normalize_knowledge_points(
            value.get("knowledge_points")
        ),
        "difficulty": clamp_difficulty(value.get("difficulty")),
        "error_type": clean_text(value.get("error_type"), 800),
        "final_answer": clean_text(
            value.get("final_answer", value.get("answer", "")), 8000
        ),
        "solution": solution,
        "variants": normalize_variants(value.get("variants")),
        "uncertainty": clean_text(value.get("uncertainty"), 3000),
    }
    if require_core:
        if not content["recognized_text"]:
            raise HttpError(400, "请先填写题目识别内容")
        if not content["final_answer"]:
            raise HttpError(400, "请先填写最终答案")
        if not content["solution"]:
            raise HttpError(400, "请先填写解答步骤")
    return content


def parse_json_object(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("AI JSON is not an object")
    return value


def parse_json_column(value) -> dict | None:
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def generate_password(length: int = 14) -> str:
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


def validate_password(password: str) -> str:
    if not isinstance(password, str):
        raise HttpError(400, "密码格式不正确")
    if len(password) < 8:
        raise HttpError(400, "密码至少需要 8 位")
    if len(password) > 200:
        raise HttpError(400, "密码长度过长")
    if any(ord(ch) < 32 for ch in password):
        raise HttpError(400, "密码包含非法字符")
    return password


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
        maxmem=64 * 1024 * 1024,
    )
    return "scrypt$16384$8$1${}${}".format(
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if algorithm != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
            maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def session_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def validate_username(value, *, allow_unset: bool = False) -> str:
    if value is None and allow_unset:
        return ""
    if not isinstance(value, str):
        raise HttpError(400, "用户名格式不正确")
    username = value.strip().lower()
    if not USERNAME_RE.fullmatch(username):
        raise HttpError(
            400, "用户名需为 3-32 位字母、数字、点、下划线或短横线，且以字母或数字开头"
        )
    return username


def validate_display_name(value, default: str = "") -> str:
    if value is None:
        value = default
    if not isinstance(value, str):
        raise HttpError(400, "显示名称格式不正确")
    name = clean_text(value, 30)
    if not name:
        raise HttpError(400, "请填写显示名称")
    return name


def validate_username_or_error(value) -> str:
    try:
        return validate_username(value)
    except HttpError as exc:
        raise HttpError(exc.status, exc.message) from exc


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def init_db() -> None:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    Path(UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
    Path(VIDEO_DIR).mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=20)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(SCHEMA)
        user_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(users)")
        }
        if "approval_status" not in user_columns:
            connection.execute(
                "ALTER TABLE users ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'approved'"
            )
        if "registration_note" not in user_columns:
            connection.execute(
                "ALTER TABLE users ADD COLUMN registration_note TEXT NOT NULL DEFAULT ''"
            )
        if "approved_at" not in user_columns:
            connection.execute("ALTER TABLE users ADD COLUMN approved_at TEXT")
        connection.commit()
    finally:
        connection.close()


@contextmanager
def database():
    connection = sqlite3.connect(DB_PATH, timeout=20)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 20000")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def reset_stale_processing() -> None:
    with database() as connection:
        connection.execute(
            """
            UPDATE submissions
            SET status = 'queued', started_at = NULL, updated_at = ?
            WHERE status = 'processing'
            """,
            (now_iso(),),
        )


def user_public(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "approval_status": row["approval_status"],
        "created_at": row["created_at"],
    }


def create_session(
    connection: sqlite3.Connection, user_id: int, ip: str, user_agent: str
) -> tuple[str, int]:
    token = secrets.token_urlsafe(32)
    now = now_ts()
    expires = now + SESSION_TTL_DAYS * 86400
    connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
    connection.execute(
        """
        INSERT INTO sessions (token_hash, user_id, created_at, expires_at, ip, user_agent)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            session_digest(token),
            user_id,
            now,
            expires,
            ip[:64],
            user_agent[:300],
        ),
    )
    return token, SESSION_TTL_DAYS * 86400


# ---------------------------------------------------------------------------
# AI client
# ---------------------------------------------------------------------------


def call_ai(
    image_bytes: bytes, image_mime: str, student_note: str
) -> tuple[dict, str | None]:
    if not AI_KEY:
        raise AIError("AI 服务尚未配置，请联系管理员设置 DEEPSEEK_API_KEY。")

    data_url = "data:{};base64,{}".format(
        image_mime, base64.b64encode(image_bytes).decode("ascii")
    )
    prompt = "请处理这张学生上传的题目图片。"
    if student_note:
        prompt += "\n学生补充说明：" + student_note
    else:
        prompt += "\n学生补充说明：无。"

    payload = {
        "model": AI_MODEL,
        "messages": [
            {"role": "system", "content": AI_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": AI_MAX_OUTPUT_TOKENS,
        "temperature": 0.2,
        "stream": False,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_error: Exception | None = None
    for attempt in range(1, AI_MAX_ATTEMPTS + 1):
        request = urllib.request.Request(
            AI_BASE_URL + "/chat/completions",
            data=body,
            headers={
                "Authorization": "Bearer " + AI_KEY,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "leetsinua-study/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=AI_TIMEOUT_SECONDS
            ) as response:
                raw = response.read()
            result = json.loads(raw.decode("utf-8"))
            choices = result.get("choices") or []
            if not choices:
                raise AIError("AI 服务没有返回结果，请稍后重试。")
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "")
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                )
            if not isinstance(content, str) or not content.strip():
                raise AIError("AI 没有返回可解析的内容，请稍后重试。")
            normalized = normalize_content(parse_json_object(content))
            return normalized, result.get("model") or AI_MODEL
        except urllib.error.HTTPError as exc:
            last_error = exc
            code = exc.code
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:500]
            except Exception:
                pass
            log(f"AI HTTP {code}: {detail.replace(chr(10), ' ')[:300]}")
            if code in {401, 403}:
                raise AIError("AI 服务鉴权失败，请管理员检查 DEEPSEEK_API_KEY。")
            if code == 429:
                raise AIError("AI 服务请求过于频繁，请稍后重试。")
            if code == 400:
                raise AIError("AI 服务拒绝了这次请求，请重试或让老师手动填写。")
            if code in {500, 502, 503, 504} and attempt < AI_MAX_ATTEMPTS:
                time.sleep(2 * attempt)
                continue
            raise AIError(f"AI 服务暂时不可用（HTTP {code}），请稍后重试。")
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            last_error = exc
            log(f"AI network error on attempt {attempt}: {exc}")
            if attempt < AI_MAX_ATTEMPTS:
                time.sleep(2 * attempt)
                continue
            raise AIError("AI 服务连接超时，请稍后重试。")
        except AIError:
            raise
        except (json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            log(f"AI JSON parse error on attempt {attempt}: {exc}")
            if attempt < AI_MAX_ATTEMPTS:
                time.sleep(1.5)
                continue
            raise AIError("AI 返回格式异常，请老师手动填写或重新生成。")
        except Exception as exc:
            last_error = exc
            log(f"AI unexpected error: {type(exc).__name__}: {exc}")
            traceback.print_exc()
            raise AIError("AI 处理异常，请稍后重试。")
    raise AIError("AI 处理失败，请稍后重试。") from last_error


# ---------------------------------------------------------------------------
# Background worker
# ---------------------------------------------------------------------------

_worker_wake = threading.Event()
_worker_lock = threading.Lock()


def wake_worker() -> None:
    _worker_wake.set()


def _claim_next_submission() -> dict | None:
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """
            SELECT * FROM submissions
            WHERE status = 'queued'
            ORDER BY created_at ASC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            return None
        now = now_iso()
        connection.execute(
            """
            UPDATE submissions
            SET status = 'processing', started_at = ?, updated_at = ?
            WHERE id = ? AND status = 'queued'
            """,
            (now, now, row["id"]),
        )
        return dict(row)


def _safe_upload_path(filename: str) -> Path:
    base = Path(UPLOAD_DIR).resolve()
    candidate = (base / filename).resolve()
    if base != candidate and base not in candidate.parents:
        raise AIError("上传文件路径异常。")
    return candidate


def _process_submission(row: dict) -> None:
    submission_id = row["id"]
    try:
        path = _safe_upload_path(row["image_file"])
        if not path.is_file():
            raise AIError("题目图片文件丢失，请让学生重新上传。")
        image_bytes = path.read_bytes()
        content, model = call_ai(
            image_bytes, row["image_mime"], row["student_note"]
        )
        now = now_iso()
        with database() as connection:
            connection.execute(
                """
                UPDATE submissions
                SET status = 'pending_review',
                    ai_json = ?,
                    model = ?,
                    ai_error = NULL,
                    completed_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(content, ensure_ascii=False, separators=(",", ":")),
                    model,
                    now,
                    now,
                    submission_id,
                ),
            )
        log(f"AI finished submission {submission_id} ({model})")
    except Exception as exc:
        message = str(exc) if isinstance(exc, AIError) else "AI 处理异常，请稍后重试。"
        if not isinstance(exc, AIError):
            log(f"AI processing failed for {submission_id}: {exc}")
            traceback.print_exc()
        else:
            log(f"AI processing failed for {submission_id}: {message}")
        now = now_iso()
        try:
            with database() as connection:
                connection.execute(
                    """
                    UPDATE submissions
                    SET status = 'ai_failed',
                        ai_error = ?,
                        completed_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (message[:1000], now, now, submission_id),
                )
        except Exception:
            traceback.print_exc()


def worker_loop() -> None:
    while True:
        try:
            row = _claim_next_submission()
            if row is None:
                _worker_wake.wait(1.5)
                _worker_wake.clear()
                continue
            log(f"AI started submission {row['id']}")
            _process_submission(row)
        except Exception:
            traceback.print_exc()
            time.sleep(1.0)


def start_workers() -> None:
    for index in range(AI_WORKERS):
        thread = threading.Thread(
            target=worker_loop, name=f"study-ai-worker-{index + 1}", daemon=True
        )
        thread.start()
    wake_worker()


# ---------------------------------------------------------------------------
# Authentication helpers
# ---------------------------------------------------------------------------

_LOGIN_FAILURE_LOCK = threading.Lock()
_LOGIN_FAILURES: dict[str, list[float]] = {}
LOGIN_WINDOW_SECONDS = 600
LOGIN_MAX_FAILURES = 8


def login_blocked(key: str) -> bool:
    now = time.time()
    with _LOGIN_FAILURE_LOCK:
        failures = [
            stamp for stamp in _LOGIN_FAILURES.get(key, []) if now - stamp < LOGIN_WINDOW_SECONDS
        ]
        if failures:
            _LOGIN_FAILURES[key] = failures
        else:
            _LOGIN_FAILURES.pop(key, None)
        return len(failures) >= LOGIN_MAX_FAILURES


def record_login_failure(key: str) -> None:
    now = time.time()
    with _LOGIN_FAILURE_LOCK:
        failures = [
            stamp for stamp in _LOGIN_FAILURES.get(key, []) if now - stamp < LOGIN_WINDOW_SECONDS
        ]
        failures.append(now)
        _LOGIN_FAILURES[key] = failures
        if len(_LOGIN_FAILURES) > 5000:
            for old_key in list(_LOGIN_FAILURES)[:1000]:
                _LOGIN_FAILURES.pop(old_key, None)


def clear_login_failure(key: str) -> None:
    with _LOGIN_FAILURE_LOCK:
        _LOGIN_FAILURES.pop(key, None)


_REGISTER_LOCK = threading.Lock()
_REGISTER_ATTEMPTS: dict[str, list[float]] = {}
REGISTER_WINDOW_SECONDS = 3600
REGISTER_MAX_ATTEMPTS = 5


def register_rate_limited(key: str) -> bool:
    now = time.time()
    with _REGISTER_LOCK:
        attempts = [
            stamp
            for stamp in _REGISTER_ATTEMPTS.get(key, [])
            if now - stamp < REGISTER_WINDOW_SECONDS
        ]
        if attempts:
            _REGISTER_ATTEMPTS[key] = attempts
        else:
            _REGISTER_ATTEMPTS.pop(key, None)
        return len(attempts) >= REGISTER_MAX_ATTEMPTS


def record_register_attempt(key: str) -> None:
    now = time.time()
    with _REGISTER_LOCK:
        attempts = [
            stamp
            for stamp in _REGISTER_ATTEMPTS.get(key, [])
            if now - stamp < REGISTER_WINDOW_SECONDS
        ]
        attempts.append(now)
        _REGISTER_ATTEMPTS[key] = attempts
        if len(_REGISTER_ATTEMPTS) > 5000:
            for old_key in list(_REGISTER_ATTEMPTS)[:1000]:
                _REGISTER_ATTEMPTS.pop(old_key, None)


def session_token_from_handler(handler: "ApiHandler") -> str | None:
    cookie_header = handler.headers.get("Cookie")
    if not cookie_header:
        return None
    jar = SimpleCookie()
    try:
        jar.load(cookie_header)
    except Exception:
        return None
    morsel = jar.get(COOKIE_NAME)
    if morsel is None:
        return None
    token = morsel.value
    if not token or len(token) > 200:
        return None
    return token


def get_session_user(
    handler: "ApiHandler", connection: sqlite3.Connection
) -> sqlite3.Row | None:
    token = session_token_from_handler(handler)
    if not token:
        return None
    row = connection.execute(
        """
        SELECT u.*
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1
          AND u.approval_status = 'approved'
        """,
        (session_digest(token), now_ts()),
    ).fetchone()
    return row


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------


class ApiHandler(BaseHTTPRequestHandler):
    server_version = "LeetsinuaStudy"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # ---- response helpers ----

    def add_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        self.send_header("X-Robots-Tag", "noindex, nofollow")

    def send_json(self, status: int, payload: dict, headers=None) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.add_security_headers()
        for key, value in headers or []:
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def send_redirect(self, location: str, status: int = 302) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.add_security_headers()
        self.end_headers()

    def send_page(self, filename: str, status: int = 200) -> None:
        path = (Path(PAGES_DIR) / filename).resolve()
        base = Path(PAGES_DIR).resolve()
        if base not in path.parents and path != base:
            raise HttpError(404, "页面不存在")
        try:
            data = path.read_bytes()
        except OSError:
            raise HttpError(404, "页面不存在")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.add_security_headers()
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def send_static(self, relative_path: str) -> None:
        relative_path = unquote(relative_path).lstrip("/")
        if not relative_path or "\\" in relative_path:
            raise HttpError(404, "文件不存在")
        base = Path(STATIC_DIR).resolve()
        path = (base / relative_path).resolve()
        if base not in path.parents:
            raise HttpError(404, "文件不存在")
        if not path.is_file():
            raise HttpError(404, "文件不存在")
        if path.name.startswith("."):
            raise HttpError(404, "文件不存在")
        extension = path.suffix.lower()
        content_type = {
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".ico": "image/x-icon",
            ".woff2": "font/woff2",
            ".woff": "font/woff",
            ".ttf": "font/ttf",
        }.get(extension) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        try:
            size = path.stat().st_size
        except OSError:
            raise HttpError(404, "文件不存在")
        cache = "public, max-age=300"
        if "/vendor/katex/" in str(path):
            cache = "public, max-age=2592000, immutable"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", cache)
        self.add_security_headers()
        self.end_headers()
        if self.command != "HEAD":
            try:
                with path.open("rb") as handle:
                    shutil.copyfileobj(handle, self.wfile, 64 * 1024)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def send_image(self, row: sqlite3.Row) -> None:
        base = Path(UPLOAD_DIR).resolve()
        path = (base / row["image_file"]).resolve()
        if base not in path.parents or not path.is_file():
            raise HttpError(404, "图片不存在")
        try:
            size = path.stat().st_size
        except OSError:
            raise HttpError(404, "图片不存在")
        self.send_response(200)
        self.send_header("Content-Type", row["image_mime"])
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", "inline")
        self.send_header("Cache-Control", "private, no-store")
        self.add_security_headers()
        self.end_headers()
        if self.command != "HEAD":
            try:
                with path.open("rb") as handle:
                    shutil.copyfileobj(handle, self.wfile, 64 * 1024)
            except (BrokenPipeError, ConnectionResetError):
                pass

    @staticmethod
    def parse_range(range_header: str | None, size: int):
        if size <= 0:
            return "invalid"
        if not range_header:
            return None
        if not range_header.startswith("bytes="):
            return "invalid"
        spec = range_header[6:].split(",", 1)[0].strip()
        if "-" not in spec:
            return "invalid"
        start_text, end_text = spec.split("-", 1)
        try:
            if start_text == "":
                if end_text == "":
                    return "invalid"
                suffix = int(end_text)
                if suffix <= 0:
                    return "invalid"
                start = max(0, size - suffix)
                end = size - 1
            else:
                start = int(start_text)
                if start < 0:
                    return "invalid"
                if end_text:
                    end = int(end_text)
                else:
                    end = size - 1
                if start > end or start >= size:
                    return "invalid"
                end = min(end, size - 1)
        except ValueError:
            return "invalid"
        return start, end

    def send_video(self, row: sqlite3.Row) -> None:
        base = Path(VIDEO_DIR).resolve()
        path = (base / row["stored_name"]).resolve()
        if base not in path.parents or not path.is_file():
            raise HttpError(404, "视频不存在")
        try:
            size = path.stat().st_size
        except OSError:
            raise HttpError(404, "视频不存在")
        parsed = self.parse_range(self.headers.get("Range"), size)
        if parsed == "invalid":
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.add_security_headers()
            self.end_headers()
            return
        if parsed:
            start, end = parsed
            partial = True
        else:
            start, end = 0, size - 1
            partial = False
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", row["mime"])
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Disposition", "inline")
        self.send_header("Cache-Control", "private, no-store")
        self.add_security_headers()
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with path.open("rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # ---- request helpers ----

    def client_ip(self) -> str:
        real_ip = self.headers.get("X-Real-IP", "").strip()
        if real_ip:
            return real_ip
        forwarded = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        if forwarded:
            return forwarded
        return self.client_address[0] if self.client_address else ""

    def user_agent(self) -> str:
        return self.headers.get("User-Agent", "")[:300]

    def read_json(self, max_bytes: int = 64 * 1024) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise HttpError(400, "无效的请求")
        if length <= 0:
            raise HttpError(400, "请求内容为空")
        if length > max_bytes:
            self.close_connection = True
            raise HttpError(413, "请求内容过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HttpError(400, "无效的 JSON")
        if not isinstance(data, dict):
            raise HttpError(400, "无效的请求")
        return data

    def discard_body(self, max_bytes: int = 64 * 1024) -> None:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self.close_connection = True
            raise HttpError(400, "无效的请求")
        if length < 0 or length > max_bytes:
            self.close_connection = True
            raise HttpError(413, "请求内容过大")
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(64 * 1024, remaining))
            if not chunk:
                self.close_connection = True
                raise HttpError(400, "请求内容不完整")
            remaining -= len(chunk)

    def origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if origin:
            return origin.rstrip("/") in ALLOWED_ORIGINS
        referer = self.headers.get("Referer")
        if referer:
            parsed = urlparse(referer)
            return f"{parsed.scheme}://{parsed.netloc}".rstrip(
                "/"
            ) in ALLOWED_ORIGINS
        return False

    def require_origin(self) -> None:
        if not self.origin_ok():
            self.close_connection = True
            raise HttpError(403, "来源校验失败")

    def current_user(self, connection: sqlite3.Connection) -> sqlite3.Row:
        row = get_session_user(self, connection)
        if row is None:
            raise HttpError(401, "请先登录")
        return row

    def current_teacher(self, connection: sqlite3.Connection) -> sqlite3.Row:
        row = self.current_user(connection)
        if row["role"] != "teacher":
            raise HttpError(403, "需要老师权限")
        return row

    def current_student(self, connection: sqlite3.Connection) -> sqlite3.Row:
        row = self.current_user(connection)
        if row["role"] != "student":
            raise HttpError(403, "需要学生权限")
        return row

    def session_cookie(self, token: str, max_age: int) -> str:
        parts = [
            f"{COOKIE_NAME}={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
        ]
        if COOKIE_SECURE:
            parts.append("Secure")
        return "; ".join(parts)

    def clear_cookie(self) -> str:
        parts = [
            f"{COOKIE_NAME}=",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            "Max-Age=0",
            "Expires=Thu, 01 Jan 1970 00:00:00 GMT",
        ]
        if COOKIE_SECURE:
            parts.append("Secure")
        return "; ".join(parts)

    # ---- dispatch ----

    def do_GET(self):
        try:
            self.handle_get()
        except HttpError as exc:
            if urlparse(self.path).path.startswith("/api/"):
                self.send_json(exc.status, {"error": exc.message})
            else:
                self.send_page("404.html", exc.status) if exc.status == 404 else self.send_json(exc.status, {"error": exc.message})
        except Exception:
            traceback.print_exc()
            try:
                if urlparse(self.path).path.startswith("/api/"):
                    self.send_json(500, {"error": "服务器内部错误"})
                else:
                    self.send_page("404.html", 500)
            except Exception:
                pass

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        try:
            self.require_origin()
            self.handle_post()
        except HttpError as exc:
            self.send_json(exc.status, {"error": exc.message})
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "服务器内部错误"})

    # ---- page routes ----

    def handle_get(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/"):
            self.handle_api_get(path, parsed)
            return
        if path == "/static" or path.startswith("/static/"):
            self.send_static(path[len("/static/") :] if path.startswith("/static/") else "")
            return
        if path == "/robots.txt":
            self.send_allowed_robots()
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.add_security_headers()
            self.end_headers()
            return
        if path == "/privacy":
            self.send_page("privacy.html")
            return

        with database() as connection:
            user = get_session_user(self, connection)

        if path == "/":
            if user is None:
                self.send_redirect("/login")
            elif user["role"] == "teacher":
                self.send_redirect("/teacher")
            else:
                self.send_redirect("/student")
            return
        if path == "/login":
            if user is not None:
                self.send_redirect("/teacher" if user["role"] == "teacher" else "/student")
            else:
                self.send_page("login.html")
            return
        if path == "/register":
            if user is not None:
                self.send_redirect("/teacher" if user["role"] == "teacher" else "/student")
            else:
                self.send_page("register.html")
            return
        if path == "/student":
            if user is None:
                self.send_redirect("/login")
            elif user["role"] != "student":
                self.send_redirect("/teacher")
            else:
                self.send_page("student.html")
            return
        if path == "/teacher":
            if user is None:
                self.send_redirect("/login")
            elif user["role"] != "teacher":
                self.send_redirect("/student")
            else:
                self.send_page("teacher.html")
            return
        self.send_page("404.html", 404)

    def send_allowed_robots(self) -> None:
        body = b"User-agent: *\nDisallow: /\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.add_security_headers()
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    # ---- API GET routes ----

    def handle_api_get(self, path: str, parsed) -> None:
        if path == "/api/health":
            self.api_health()
        elif path == "/api/me":
            self.api_me()
        elif path == "/api/student/submissions":
            self.api_student_submissions()
        elif re.fullmatch(r"/api/student/submissions/[A-Za-z0-9_-]+", path):
            self.api_student_submission(path.rsplit("/", 1)[-1])
        elif path == "/api/student/videos":
            self.api_student_videos()
        elif re.fullmatch(r"/api/uploads/[A-Za-z0-9_-]+", path):
            self.api_upload(path.rsplit("/", 1)[-1])
        elif re.fullmatch(r"/api/videos/[A-Za-z0-9_-]+/content", path):
            self.api_video_content(path.split("/")[-2])
        elif path == "/api/teacher/summary":
            self.api_teacher_summary()
        elif path == "/api/teacher/submissions":
            self.api_teacher_submissions(parsed)
        elif re.fullmatch(r"/api/teacher/submissions/[A-Za-z0-9_-]+", path):
            self.api_teacher_submission(path.rsplit("/", 1)[-1])
        elif path == "/api/teacher/students":
            self.api_teacher_students()
        elif path == "/api/teacher/registrations":
            self.api_teacher_registrations()
        elif path == "/api/teacher/videos":
            self.api_teacher_videos()
        else:
            raise HttpError(404, "接口不存在")

    def api_health(self) -> None:
        database_ok = True
        try:
            with database() as connection:
                connection.execute("SELECT 1").fetchone()
        except Exception:
            database_ok = False
        self.send_json(
            200,
            {
                "status": "ok" if database_ok else "degraded",
                "service": "leetsinua-study",
                "ai_configured": bool(AI_KEY),
                "model": AI_MODEL if AI_KEY else None,
                "review_required": True,
            },
        )

    def api_me(self) -> None:
        with database() as connection:
            user = self.current_user(connection)
            payload = user_public(user)
        self.send_json(200, {"user": payload})

    def api_student_submissions(self) -> None:
        with database() as connection:
            user = self.current_student(connection)
            rows = connection.execute(
                """
                SELECT * FROM submissions
                WHERE student_id = ?
                ORDER BY created_at DESC
                LIMIT 100
                """,
                (user["id"],),
            ).fetchall()
        submissions = [self.student_submission_payload(row, detail=False) for row in rows]
        self.send_json(200, {"submissions": submissions})

    def api_student_submission(self, submission_id: str) -> None:
        with database() as connection:
            user = self.current_student(connection)
            row = connection.execute(
                "SELECT * FROM submissions WHERE id = ? AND student_id = ?",
                (submission_id, user["id"]),
            ).fetchone()
            video_rows = connection.execute(
                """
                SELECT v.*,
                       s.final_json AS submission_final_json,
                       s.ai_json AS submission_ai_json,
                       u.display_name AS audience_display_name
                FROM videos v
                LEFT JOIN submissions s ON s.id = v.submission_id
                LEFT JOIN users u ON u.id = v.student_id
                WHERE v.submission_id = ? AND v.student_id = ?
                ORDER BY v.created_at DESC
                """,
                (submission_id, user["id"]),
            ).fetchall()
        if row is None:
            raise HttpError(404, "题目不存在")
        payload = self.student_submission_payload(row, detail=True)
        payload["videos"] = [self.video_payload(video) for video in video_rows]
        self.send_json(
            200, {"submission": payload}
        )

    def api_upload(self, submission_id: str) -> None:
        with database() as connection:
            user = self.current_user(connection)
            row = connection.execute(
                "SELECT * FROM submissions WHERE id = ?", (submission_id,)
            ).fetchone()
        if row is None:
            raise HttpError(404, "图片不存在")
        allowed = False
        if user["role"] == "student" and row["student_id"] == user["id"]:
            allowed = True
        if user["role"] == "teacher" and row["teacher_id"] == user["id"]:
            allowed = True
        if not allowed:
            raise HttpError(404, "图片不存在")
        self.send_image(row)

    def api_student_videos(self) -> None:
        with database() as connection:
            student = self.current_student(connection)
            if not student["teacher_id"]:
                rows = []
            else:
                rows = connection.execute(
                    """
                    SELECT v.*,
                           s.final_json AS submission_final_json,
                           s.ai_json AS submission_ai_json,
                           u.display_name AS audience_display_name
                    FROM videos v
                    LEFT JOIN submissions s ON s.id = v.submission_id
                    LEFT JOIN users u ON u.id = v.student_id
                    WHERE v.teacher_id = ?
                      AND (v.student_id IS NULL OR v.student_id = ?)
                    ORDER BY v.created_at DESC
                    LIMIT 200
                    """,
                    (student["teacher_id"], student["id"]),
                ).fetchall()
        self.send_json(
            200,
            {"videos": [self.video_payload(row) for row in rows]},
        )

    def api_video_content(self, video_id: str) -> None:
        with database() as connection:
            user = self.current_user(connection)
            row = connection.execute(
                "SELECT * FROM videos WHERE id = ?", (video_id,)
            ).fetchone()
        if row is None:
            raise HttpError(404, "视频不存在")
        allowed = False
        if user["role"] == "teacher":
            allowed = row["teacher_id"] == user["id"]
        elif user["teacher_id"] == row["teacher_id"]:
            allowed = row["student_id"] is None or row["student_id"] == user["id"]
        if not allowed:
            raise HttpError(404, "视频不存在")
        self.send_video(row)

    def api_teacher_summary(self) -> None:
        with database() as connection:
            teacher = self.current_teacher(connection)
            counts = connection.execute(
                """
                SELECT
                    SUM(CASE WHEN status IN ('queued','processing','pending_review','ai_failed') THEN 1 ELSE 0 END) AS pending,
                    SUM(CASE WHEN status = 'approved' THEN 1 ELSE 0 END) AS approved,
                    COUNT(*) AS total
                FROM submissions
                WHERE teacher_id = ?
                """,
                (teacher["id"],),
            ).fetchone()
            student_count = connection.execute(
                """
                SELECT COUNT(*) FROM users
                WHERE role = 'student' AND teacher_id = ?
                  AND approval_status = 'approved'
                """,
                (teacher["id"],),
            ).fetchone()[0]
            pending_registrations = connection.execute(
                """
                SELECT COUNT(*) FROM users
                WHERE role = 'student' AND teacher_id = ?
                  AND approval_status = 'pending'
                """,
                (teacher["id"],),
            ).fetchone()[0]
            video_count = connection.execute(
                "SELECT COUNT(*) FROM videos WHERE teacher_id = ?",
                (teacher["id"],),
            ).fetchone()[0]
        self.send_json(
            200,
            {
                "pending": int(counts["pending"] or 0),
                "approved": int(counts["approved"] or 0),
                "students": int(student_count or 0),
                "pending_registrations": int(pending_registrations or 0),
                "videos": int(video_count or 0),
                "total": int(counts["total"] or 0),
            },
        )

    def api_teacher_submissions(self, parsed) -> None:
        query = parse_qs(parsed.query)
        status_filter = (query.get("status") or ["pending"])[0]
        if status_filter not in {"pending", "approved", "all"}:
            raise HttpError(400, "无效的筛选条件")
        with database() as connection:
            teacher = self.current_teacher(connection)
            if status_filter == "pending":
                condition = "s.status IN ('queued','processing','pending_review','ai_failed')"
                params: tuple = (teacher["id"],)
            elif status_filter == "approved":
                condition = "s.status = 'approved'"
                params = (teacher["id"],)
            else:
                condition = "1 = 1"
                params = (teacher["id"],)
            rows = connection.execute(
                f"""
                SELECT s.*, u.username AS student_username, u.display_name AS student_display_name
                FROM submissions s
                JOIN users u ON u.id = s.student_id
                WHERE s.teacher_id = ? AND {condition}
                ORDER BY s.created_at DESC
                LIMIT 200
                """,
                params,
            ).fetchall()
        submissions = [self.teacher_submission_payload(row, detail=False) for row in rows]
        self.send_json(200, {"submissions": submissions})

    def api_teacher_submission(self, submission_id: str) -> None:
        with database() as connection:
            teacher = self.current_teacher(connection)
            row = connection.execute(
                """
                SELECT s.*, u.username AS student_username, u.display_name AS student_display_name
                FROM submissions s
                JOIN users u ON u.id = s.student_id
                WHERE s.id = ? AND s.teacher_id = ?
                """,
                (submission_id, teacher["id"]),
            ).fetchone()
        if row is None:
            raise HttpError(404, "题目不存在")
        self.send_json(
            200, {"submission": self.teacher_submission_payload(row, detail=True)}
        )

    def api_teacher_students(self) -> None:
        with database() as connection:
            teacher = self.current_teacher(connection)
            rows = connection.execute(
                """
                SELECT u.*,
                    (SELECT COUNT(*) FROM submissions s WHERE s.student_id = u.id) AS submission_count
                FROM users u
                WHERE u.role = 'student' AND u.teacher_id = ?
                  AND u.approval_status = 'approved'
                ORDER BY u.created_at DESC
                """,
                (teacher["id"],),
            ).fetchall()
        self.send_json(
            200,
            {
                "students": [
                    {
                        **user_public(row),
                        "active": bool(row["active"]),
                        "submission_count": int(row["submission_count"] or 0),
                    }
                    for row in rows
                ]
            },
        )

    def api_teacher_videos(self) -> None:
        with database() as connection:
            teacher = self.current_teacher(connection)
            rows = connection.execute(
                """
                SELECT v.*,
                       s.final_json AS submission_final_json,
                       s.ai_json AS submission_ai_json,
                       u.display_name AS audience_display_name
                FROM videos v
                LEFT JOIN submissions s ON s.id = v.submission_id
                LEFT JOIN users u ON u.id = v.student_id
                WHERE v.teacher_id = ?
                ORDER BY v.created_at DESC
                LIMIT 200
                """,
                (teacher["id"],),
            ).fetchall()
        self.send_json(
            200,
            {
                "videos": [
                    self.video_payload(row, include_audience=True)
                    for row in rows
                ]
            },
        )

    def api_teacher_registrations(self) -> None:
        with database() as connection:
            teacher = self.current_teacher(connection)
            rows = connection.execute(
                """
                SELECT * FROM users
                WHERE role = 'student' AND teacher_id = ?
                  AND approval_status = 'pending'
                ORDER BY created_at DESC
                """,
                (teacher["id"],),
            ).fetchall()
        self.send_json(
            200,
            {
                "registrations": [
                    {
                        **user_public(row),
                        "registration_note": row["registration_note"],
                    }
                    for row in rows
                ]
            },
        )

    def api_teacher_registration_decision(
        self, student_id: int, *, approve: bool
    ) -> None:
        self.discard_body()
        now = now_iso()
        with database() as connection:
            teacher = self.current_teacher(connection)
            row = connection.execute(
                """
                SELECT id FROM users
                WHERE id = ? AND role = 'student' AND teacher_id = ?
                  AND approval_status = 'pending'
                """,
                (student_id, teacher["id"]),
            ).fetchone()
            if row is None:
                raise HttpError(404, "注册申请不存在或已处理")
            if approve:
                connection.execute(
                    """
                    UPDATE users
                    SET approval_status = 'approved', approved_at = ?,
                        active = 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (now, now, student_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE users
                    SET approval_status = 'rejected', approved_at = NULL,
                        active = 0, updated_at = ?
                    WHERE id = ?
                    """,
                    (now, student_id),
                )
                connection.execute(
                    "DELETE FROM sessions WHERE user_id = ?", (student_id,)
                )
        self.send_json(
            200,
            {"ok": True, "status": "approved" if approve else "rejected"},
        )

    # ---- payload builders ----

    def student_submission_payload(self, row: sqlite3.Row, *, detail: bool) -> dict:
        status = "approved" if row["status"] == "approved" else "reviewing"
        content = parse_json_column(row["final_json"]) if status == "approved" else None
        base = {
            "id": row["id"],
            "status": status,
            "created_at": row["created_at"],
            "reviewed_at": row["reviewed_at"] if status == "approved" else None,
            "image_url": f"/api/uploads/{row['id']}",
            "student_note": row["student_note"],
        }
        if status == "approved" and content:
            normalized = normalize_content(content)
            base.update(
                {
                    "subject": normalized["subject"],
                    "grade": normalized["grade"],
                    "knowledge_points": normalized["knowledge_points"],
                    "difficulty": normalized["difficulty"],
                    "error_type": normalized["error_type"],
                    "recognized_text": normalized["recognized_text"],
                    "final_answer": normalized["final_answer"],
                    "solution": normalized["solution"],
                    "variants": normalized["variants"],
                    "teacher_comment": row["teacher_comment"],
                    "title": self.make_title(normalized["recognized_text"]),
                }
            )
        else:
            base["title"] = "题目待老师审核"
        if not detail:
            base.pop("recognized_text", None)
            base.pop("final_answer", None)
            base.pop("solution", None)
            base.pop("variants", None)
            base.pop("error_type", None)
        return base

    def teacher_submission_payload(self, row: sqlite3.Row, *, detail: bool) -> dict:
        content = parse_json_column(row["final_json"])
        ai_content = parse_json_column(row["ai_json"])
        shown = content or ai_content or {}
        base = {
            "id": row["id"],
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "reviewed_at": row["reviewed_at"],
            "student": {
                "id": row["student_id"],
                "username": row["student_username"],
                "display_name": row["student_display_name"],
            },
            "image_url": f"/api/uploads/{row['id']}",
            "student_note": row["student_note"],
            "teacher_comment": row["teacher_comment"],
            "ai_error": row["ai_error"],
            "model": row["model"],
            "subject": shown.get("subject", "") if isinstance(shown, dict) else "",
            "grade": shown.get("grade", "") if isinstance(shown, dict) else "",
            "knowledge_points": shown.get("knowledge_points", []) if isinstance(shown, dict) else [],
            "title": self.make_title(
                (shown or {}).get("recognized_text", "") if isinstance(shown, dict) else ""
            )
            or "待老师处理",
        }
        if detail:
            base["ai"] = ai_content
            base["content"] = content
            base["started_at"] = row["started_at"]
            base["completed_at"] = row["completed_at"]
        return base

    @staticmethod
    def make_title(text: str, limit: int = 64) -> str:
        first = (text or "").strip().splitlines()[0].strip() if (text or "").strip() else ""
        if len(first) > limit:
            first = first[: limit - 1] + "…"
        return first

    def video_payload(self, row: sqlite3.Row, *, include_audience: bool = False) -> dict:
        content = (
            parse_json_column(row["submission_final_json"])
            or parse_json_column(row["submission_ai_json"])
            or {}
        )
        payload = {
            "id": row["id"],
            "title": row["title"],
            "description": row["description"],
            "created_at": row["created_at"],
            "submission_id": row["submission_id"],
            "submission_title": (
                self.make_title(content.get("recognized_text", ""))
                if row["submission_id"]
                else ""
            ),
            "student_id": row["student_id"],
            "size": int(row["size"] or 0),
            "mime": row["mime"],
            "original_name": row["original_name"],
            "url": f"/api/videos/{row['id']}/content",
        }
        if include_audience:
            payload["student_display_name"] = row["audience_display_name"] or ""
        return payload

    # ---- API POST routes ----

    def handle_post(self):
        path = urlparse(self.path).path
        if path == "/api/auth/login":
            self.api_login()
        elif path == "/api/auth/register":
            self.api_register()
        elif path == "/api/auth/logout":
            self.api_logout()
        elif path == "/api/account/password":
            self.api_change_password()
        elif path == "/api/student/submissions":
            self.api_student_create_submission()
        elif re.fullmatch(r"/api/teacher/submissions/[A-Za-z0-9_-]+/review", path):
            self.api_teacher_review(path.split("/")[-2])
        elif re.fullmatch(r"/api/teacher/submissions/[A-Za-z0-9_-]+/regenerate", path):
            self.api_teacher_regenerate(path.split("/")[-2])
        elif path == "/api/teacher/students":
            self.api_teacher_create_student()
        elif re.fullmatch(r"/api/teacher/students/[0-9]+/reset-password", path):
            self.api_teacher_reset_password(int(path.split("/")[-2]))
        elif path == "/api/teacher/videos":
            self.api_teacher_video_upload()
        elif re.fullmatch(r"/api/teacher/videos/[A-Za-z0-9_-]+/delete", path):
            self.api_teacher_video_delete(path.split("/")[-2])
        elif re.fullmatch(r"/api/teacher/registrations/[0-9]+/approve", path):
            self.api_teacher_registration_decision(
                int(path.split("/")[-2]), approve=True
            )
        elif re.fullmatch(r"/api/teacher/registrations/[0-9]+/reject", path):
            self.api_teacher_registration_decision(
                int(path.split("/")[-2]), approve=False
            )
        else:
            raise HttpError(404, "接口不存在")

    def api_login(self) -> None:
        data = self.read_json(4096)
        username = data.get("username")
        password = data.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise HttpError(400, "请输入用户名和密码")
        username = username.strip().lower()
        if not username or len(username) > 64 or len(password) > 200:
            raise HttpError(400, "请输入用户名和密码")
        ip = self.client_ip()
        rate_key = f"{ip}|{username}"
        if login_blocked(rate_key):
            raise HttpError(429, "登录尝试过于频繁，请稍后再试")
        with database() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()
            if row is None or not verify_password(password, row["password_hash"]):
                record_login_failure(rate_key)
                raise HttpError(401, "用户名或密码不正确")
            clear_login_failure(rate_key)
            if row["approval_status"] == "pending":
                raise HttpError(403, "注册申请正在等待老师审核，通过后才能登录")
            if row["approval_status"] == "rejected":
                raise HttpError(403, "注册申请未通过，请联系老师")
            if not row["active"]:
                raise HttpError(403, "账号当前不可用，请联系老师")
            token, max_age = create_session(
                connection, row["id"], ip, self.user_agent()
            )
            payload = user_public(row)
        self.send_json(
            200,
            {"user": payload},
            headers=[("Set-Cookie", self.session_cookie(token, max_age))],
        )

    def api_register(self) -> None:
        data = self.read_json(4096)
        ip = self.client_ip()
        if register_rate_limited(ip):
            raise HttpError(429, "注册尝试过于频繁，请稍后再试")
        record_register_attempt(ip)
        username = validate_username(data.get("username"))
        display_name = validate_display_name(data.get("display_name"))
        password = validate_password(data.get("password"))
        note = clean_text(
            data.get("note", data.get("registration_note")),
            MAX_REGISTRATION_NOTE,
        )
        now = now_iso()
        with database() as connection:
            teacher = connection.execute(
                "SELECT id FROM users WHERE role = 'teacher' ORDER BY id LIMIT 1"
            ).fetchone()
            if teacher is None:
                raise HttpError(503, "暂时无法注册，请联系老师")
            existing = connection.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()
            if existing:
                raise HttpError(409, "用户名已被使用")
            connection.execute(
                """
                INSERT INTO users
                    (username, display_name, password_hash, role, teacher_id,
                     active, approval_status, registration_note, created_at, updated_at)
                VALUES (?, ?, ?, 'student', ?, 1, 'pending', ?, ?, ?)
                """,
                (
                    username,
                    display_name,
                    hash_password(password),
                    teacher["id"],
                    note,
                    now,
                    now,
                ),
            )
        self.send_json(
            201,
            {"ok": True, "message": "注册申请已提交，等待老师审核"},
        )

    def api_logout(self) -> None:
        self.discard_body()
        token = session_token_from_handler(self)
        if token:
            with database() as connection:
                connection.execute(
                    "DELETE FROM sessions WHERE token_hash = ?",
                    (session_digest(token),),
                )
        self.send_json(
            200,
            {"ok": True},
            headers=[("Set-Cookie", self.clear_cookie())],
        )

    def api_change_password(self) -> None:
        data = self.read_json(4096)
        current_password = data.get("current_password")
        new_password = data.get("new_password")
        if not isinstance(current_password, str) or not isinstance(new_password, str):
            raise HttpError(400, "请输入当前密码和新密码")
        new_password = validate_password(new_password)
        with database() as connection:
            user = self.current_user(connection)
            if not verify_password(current_password, user["password_hash"]):
                raise HttpError(400, "当前密码不正确")
            connection.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (hash_password(new_password), now_iso(), user["id"]),
            )
            connection.execute(
                "DELETE FROM sessions WHERE user_id = ?", (user["id"],)
            )
            token, max_age = create_session(
                connection, user["id"], self.client_ip(), self.user_agent()
            )
        self.send_json(
            200,
            {"ok": True},
            headers=[("Set-Cookie", self.session_cookie(token, max_age))],
        )

    def api_student_create_submission(self) -> None:
        data = self.read_json(MAX_UPLOAD_BYTES + 4 * 1024 * 1024)
        image_data = data.get("image_data_url")
        note = clean_text(data.get("student_note"), MAX_STUDENT_NOTE)
        if not isinstance(image_data, str):
            raise HttpError(400, "请选择题目图片")
        image_bytes, image_mime, extension = self.decode_image_data_url(image_data)
        with database() as connection:
            student = self.current_student(connection)
            if not student["teacher_id"]:
                raise HttpError(400, "学生账号尚未绑定老师")
        submission_id = secrets.token_hex(10)
        image_file = f"{submission_id}.{extension}"
        target = Path(UPLOAD_DIR) / image_file
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as handle:
                handle.write(image_bytes)
            os.chmod(target, 0o640)
            now = now_iso()
            with database() as connection:
                connection.execute(
                    """
                    INSERT INTO submissions
                        (id, student_id, teacher_id, image_file, image_mime,
                         student_note, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)
                    """,
                    (
                        submission_id,
                        student["id"],
                        student["teacher_id"],
                        image_file,
                        image_mime,
                        note,
                        now,
                        now,
                    ),
                )
        except Exception:
            try:
                target.unlink(missing_ok=True)
            except Exception:
                pass
            raise
        wake_worker()
        self.send_json(
            201,
            {
                "submission": {
                    "id": submission_id,
                    "status": "reviewing",
                    "created_at": now_iso(),
                }
            },
        )

    def api_teacher_review(self, submission_id: str) -> None:
        data = self.read_json(2 * 1024 * 1024)
        action = data.get("action")
        if action not in {"save", "publish"}:
            raise HttpError(400, "无效的操作")
        raw_content = data.get("content")
        teacher_comment = clean_text(data.get("teacher_comment"), MAX_TEACHER_COMMENT)
        content = normalize_content(raw_content, require_core=(action == "publish"))
        serialized = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
        now = now_iso()
        with database() as connection:
            teacher = self.current_teacher(connection)
            row = connection.execute(
                "SELECT status FROM submissions WHERE id = ? AND teacher_id = ?",
                (submission_id, teacher["id"]),
            ).fetchone()
            if row is None:
                raise HttpError(404, "题目不存在")
            if row["status"] in {"queued", "processing"}:
                raise HttpError(409, "AI 还在处理这道题，请稍后再审核")
            if action == "publish":
                connection.execute(
                    """
                    UPDATE submissions
                    SET final_json = ?, teacher_comment = ?, status = 'approved',
                        reviewed_at = ?, reviewed_by = ?, updated_at = ?
                    WHERE id = ? AND teacher_id = ?
                    """,
                    (
                        serialized,
                        teacher_comment,
                        now,
                        teacher["id"],
                        now,
                        submission_id,
                        teacher["id"],
                    ),
                )
                new_status = "approved"
            else:
                new_status = "approved" if row["status"] == "approved" else "pending_review"
                connection.execute(
                    """
                    UPDATE submissions
                    SET final_json = ?, teacher_comment = ?, status = ?, updated_at = ?
                    WHERE id = ? AND teacher_id = ?
                    """,
                    (
                        serialized,
                        teacher_comment,
                        new_status,
                        now,
                        submission_id,
                        teacher["id"],
                    ),
                )
        self.send_json(200, {"ok": True, "status": new_status})

    def api_teacher_regenerate(self, submission_id: str) -> None:
        self.discard_body()
        now = now_iso()
        with database() as connection:
            teacher = self.current_teacher(connection)
            row = connection.execute(
                "SELECT status FROM submissions WHERE id = ? AND teacher_id = ?",
                (submission_id, teacher["id"]),
            ).fetchone()
            if row is None:
                raise HttpError(404, "题目不存在")
            if row["status"] in {"queued", "processing"}:
                raise HttpError(409, "AI 正在处理，请稍候")
            connection.execute(
                """
                UPDATE submissions
                SET status = 'queued', ai_json = NULL, final_json = NULL,
                    ai_error = NULL, started_at = NULL, completed_at = NULL,
                    reviewed_at = NULL, reviewed_by = NULL, updated_at = ?
                WHERE id = ? AND teacher_id = ?
                """,
                (now, submission_id, teacher["id"]),
            )
        wake_worker()
        self.send_json(200, {"ok": True, "status": "queued"})

    def api_teacher_create_student(self) -> None:
        data = self.read_json(4096)
        username = validate_username(data.get("username"))
        display_name = validate_display_name(data.get("display_name"))
        provided_password = data.get("password")
        if provided_password is not None and not isinstance(provided_password, str):
            raise HttpError(400, "密码格式不正确")
        generated = False
        if provided_password:
            password = validate_password(provided_password)
        else:
            password = generate_password()
            generated = True
        now = now_iso()
        with database() as connection:
            teacher = self.current_teacher(connection)
            exists = connection.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()
            if exists:
                raise HttpError(409, "用户名已存在")
            connection.execute(
                """
                INSERT INTO users
                    (username, display_name, password_hash, role, teacher_id,
                     active, created_at, updated_at)
                VALUES (?, ?, ?, 'student', ?, 1, ?, ?)
                """,
                (
                    username,
                    display_name,
                    hash_password(password),
                    teacher["id"],
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()
        self.send_json(
            201,
            {
                "student": {**user_public(row), "submission_count": 0},
                "password": password if generated else None,
            },
        )

    def api_teacher_reset_password(self, student_id: int) -> None:
        self.discard_body()
        password = generate_password()
        with database() as connection:
            teacher = self.current_teacher(connection)
            row = connection.execute(
                "SELECT id FROM users WHERE id = ? AND role = 'student' AND teacher_id = ?",
                (student_id, teacher["id"]),
            ).fetchone()
            if row is None:
                raise HttpError(404, "学生不存在")
            connection.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (hash_password(password), now_iso(), student_id),
            )
            connection.execute(
                "DELETE FROM sessions WHERE user_id = ?", (student_id,)
            )
        self.send_json(200, {"password": password})

    def api_teacher_video_upload(self) -> None:
        try:
            self._handle_teacher_video_upload()
        except HttpError:
            self.close_connection = True
            raise

    def _handle_teacher_video_upload(self) -> None:
        with database() as connection:
            teacher = self.current_teacher(connection)
            title = decode_header_text(
                self.headers.get("X-Video-Title"), MAX_VIDEO_TITLE
            )
            if not title:
                raise HttpError(400, "请填写视频标题")
            description = decode_header_text(
                self.headers.get("X-Video-Description"), MAX_VIDEO_DESCRIPTION
            )
            original_name = decode_header_text(
                self.headers.get("X-Video-Filename"), MAX_VIDEO_FILENAME
            )
            submission_id = (self.headers.get("X-Submission-Id") or "").strip()
            if submission_id and not re.fullmatch(r"[A-Za-z0-9_-]+", submission_id):
                raise HttpError(400, "关联题目无效")
            student_id = None
            submission_title = ""
            student_display_name = ""
            if submission_id:
                submission = connection.execute(
                    """
                    SELECT s.student_id, s.final_json, s.ai_json,
                           u.display_name AS student_display_name
                    FROM submissions s
                    LEFT JOIN users u ON u.id = s.student_id
                    WHERE s.id = ? AND s.teacher_id = ?
                    """,
                    (submission_id, teacher["id"]),
                ).fetchone()
                if submission is None:
                    raise HttpError(400, "关联题目不存在")
                student_id = submission["student_id"]
                student_display_name = submission["student_display_name"] or ""
                content = (
                    parse_json_column(submission["final_json"])
                    or parse_json_column(submission["ai_json"])
                    or {}
                )
                submission_title = self.make_title(
                    content.get("recognized_text", "")
                )
            teacher_id = teacher["id"]

        mime = (
            (self.headers.get("Content-Type") or "")
            .split(";", 1)[0]
            .strip()
            .lower()
        )
        if mime not in VIDEO_MIME_EXTENSIONS:
            raise HttpError(400, "仅支持 MP4、WebM 或 MOV 视频")
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise HttpError(400, "无效的请求")
        if length <= 0:
            raise HttpError(411, "缺少视频内容")
        if length > MAX_VIDEO_BYTES:
            raise HttpError(413, "视频过大，请压缩后上传")

        first = self.rfile.read(min(16, length))
        if len(first) < 8:
            raise HttpError(400, "视频内容为空")
        if mime == "video/webm":
            valid = first[:4] == b"\x1aE\xdf\xa3"
        else:
            valid = first[4:8] == b"ftyp"
        if not valid:
            raise HttpError(400, "视频文件格式不正确")

        video_id = secrets.token_hex(10)
        extension = VIDEO_MIME_EXTENSIONS[mime]
        stored_name = f"{video_id}.{extension}"
        base = Path(VIDEO_DIR).resolve()
        base.mkdir(parents=True, exist_ok=True)
        final_path = base / stored_name
        temp_path = base / (stored_name + ".part")
        try:
            with temp_path.open("xb") as handle:
                handle.write(first)
                remaining = length - len(first)
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise HttpError(400, "视频上传中断")
                    handle.write(chunk)
                    remaining -= len(chunk)
            os.chmod(temp_path, 0o640)
            os.replace(temp_path, final_path)
            now = now_iso()
            with database() as connection:
                connection.execute(
                    """
                    INSERT INTO videos
                        (id, teacher_id, student_id, submission_id,
                         title, description, stored_name, original_name,
                         mime, size, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        video_id,
                        teacher_id,
                        student_id,
                        submission_id or None,
                        title,
                        description,
                        stored_name,
                        original_name,
                        mime,
                        length,
                        now,
                        now,
                    ),
                )
        except HttpError:
            temp_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            raise
        except Exception:
            temp_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            traceback.print_exc()
            raise HttpError(400, "视频保存失败，请重试")

        self.send_json(
            201,
            {
                "video": {
                    "id": video_id,
                    "title": title,
                    "description": description,
                    "created_at": now,
                    "submission_id": submission_id or None,
                    "submission_title": submission_title,
                    "student_id": student_id,
                    "size": length,
                    "mime": mime,
                    "original_name": original_name,
                    "url": f"/api/videos/{video_id}/content",
                    "student_display_name": student_display_name,
                }
            },
        )

    def api_teacher_video_delete(self, video_id: str) -> None:
        self.discard_body()
        with database() as connection:
            teacher = self.current_teacher(connection)
            row = connection.execute(
                "SELECT stored_name FROM videos WHERE id = ? AND teacher_id = ?",
                (video_id, teacher["id"]),
            ).fetchone()
            if row is None:
                raise HttpError(404, "视频不存在")
            connection.execute(
                "DELETE FROM videos WHERE id = ? AND teacher_id = ?",
                (video_id, teacher["id"]),
            )
        base = Path(VIDEO_DIR).resolve()
        path = (base / row["stored_name"]).resolve()
        if base in path.parents:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                traceback.print_exc()
        self.send_json(200, {"ok": True})

    # ---- upload decoding ----

    @staticmethod
    def decode_image_data_url(data_url: str) -> tuple[bytes, str, str]:
        match = re.match(
            r"^data:(image/(?:jpeg|png|webp));base64,(.+)$", data_url, re.S
        )
        if not match:
            raise HttpError(400, "仅支持 JPG、PNG 或 WebP 图片")
        mime = match.group(1)
        encoded = match.group(2)
        try:
            raw = base64.b64decode(encoded, validate=True)
        except Exception:
            raise HttpError(400, "图片编码无效")
        if not raw:
            raise HttpError(400, "图片为空")
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HttpError(413, "图片过大，请压缩后重试")
        if mime == "image/jpeg" and raw[:3] == b"\xff\xd8\xff":
            extension = "jpg"
        elif mime == "image/png" and raw[:8] == b"\x89PNG\r\n\x1a\n":
            extension = "png"
        elif (
            mime == "image/webp"
            and raw[:4] == b"RIFF"
            and raw[8:12] == b"WEBP"
        ):
            extension = "webp"
        else:
            raise HttpError(400, "图片格式与文件内容不一致")
        return raw, mime, extension


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    init_db()
    reset_stale_processing()
    start_workers()
    server = ThreadingHTTPServer((BIND_HOST, BIND_PORT), ApiHandler)
    server.daemon_threads = True
    server.allow_reuse_address = True

    def stop_server(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop_server)
    signal.signal(signal.SIGINT, stop_server)
    log(
        f"Leetsinua Study listening on {BIND_HOST}:{BIND_PORT} "
        f"(env={APP_ENV}, model={AI_MODEL}, ai_configured={bool(AI_KEY)})"
    )
    if not AI_KEY:
        log("WARNING: DEEPSEEK_API_KEY is not configured; queued submissions will fail.")
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
