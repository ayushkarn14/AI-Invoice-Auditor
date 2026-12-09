"""Shared, working-directory-independent project configuration."""

from __future__ import annotations

import os
from pathlib import Path
import yaml


PROJECT_ROOT = Path(__file__).resolve().parent


def env_path(name: str, default: Path) -> Path:
    value = os.getenv(name)
    if not value:
        return default
    path = Path(value).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://invoice:invoice@localhost:5432/invoice_auditor",
)
INCOMING_DIR = env_path("INCOMING_DIR", PROJECT_ROOT / "data" / "incoming")
PROCESSED_DIR = env_path("PROCESSED_DIR", PROJECT_ROOT / "data" / "processed")
REPORT_DIR = env_path("REPORT_DIR", PROJECT_ROOT / "outputs" / "reports")
QDRANT_DIR = env_path("QDRANT_DIR", PROJECT_ROOT / "qdrant_storage")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
ERP_API_BASE_URL = os.getenv("ERP_API_BASE_URL", "http://127.0.0.1:8000")
ERP_API_TOKEN = os.getenv("ERP_API_TOKEN", "")
BEDROCK_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "us-east-1"))
RULES_PATH = env_path("VALIDATION_RULES_PATH", PROJECT_ROOT / "AIInvoiceAuditor" / "config" / "rules.yaml")


def load_validation_rules() -> dict:
    if not RULES_PATH.exists():
        raise FileNotFoundError(f"Validation rules file not found: {RULES_PATH}")
    with RULES_PATH.open("r", encoding="utf-8") as handle:
        rules = yaml.safe_load(handle) or {}
    if not isinstance(rules, dict):
        raise ValueError("Validation rules must be a YAML mapping.")
    return rules
