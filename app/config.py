"""全局配置。所有路径都可被环境变量覆盖，便于部署与测试。"""

from __future__ import annotations

import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent

DATA_DIR = Path(os.environ.get("SUDIAN_DATA_DIR", PROJECT_ROOT / "data"))
BACKUP_DIR = Path(os.environ.get("SUDIAN_BACKUP_DIR", PROJECT_ROOT / "backups"))
WEB_DIR = PROJECT_ROOT / "web"
MIGRATIONS_DIR = APP_DIR / "migrations"

DB_PATH = Path(os.environ.get("SUDIAN_DB", DATA_DIR / "sudian.db"))
ADMIN_KEY_FILE = DATA_DIR / "admin.key"

SURVEY_VERSION = "2.0"
FEATURE_VERSION = "1.0.0"
RULE_VERSION = "1.0.0"
CLUSTER_VERSION = "1.0.0"

# 填写码策略（第 10 章）
JOIN_CODE_TTL_HOURS = int(os.environ.get("SUDIAN_JOIN_TTL_HOURS", "72"))
JOIN_CODE_PBKDF2_ITERATIONS = int(os.environ.get("SUDIAN_JOIN_ITER", "60000"))
JOIN_MAX_FAILED_ATTEMPTS = int(os.environ.get("SUDIAN_JOIN_MAX_FAIL", "20"))
JOIN_LOCK_MINUTES = int(os.environ.get("SUDIAN_JOIN_LOCK_MIN", "5"))

# 隐私：少于该成员数时隐藏成员比例细节（第 10 章）
MIN_MEMBERS_FOR_DETAIL = 3

# 聚类：样本量低于此值时拒绝给稳定结论（第 9 章）
MIN_DORMS_FOR_CLUSTER = int(os.environ.get("SUDIAN_MIN_DORMS", "8"))

HOST = os.environ.get("SUDIAN_HOST", "127.0.0.1")
PORT = int(os.environ.get("SUDIAN_PORT", "8765"))
