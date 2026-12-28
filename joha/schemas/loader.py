"""标准 JSON Schema 加载与校验通用工具。

供 user_dossier / group_dossier 等标准文档模块共用，避免各自维护一套加载逻辑。
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any

SCHEMA_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SCHEMA = "user_dossier.schema.json"


@lru_cache(maxsize=16)
def load_schema(name: str = DEFAULT_SCHEMA) -> dict[str, Any]:
    """读取标准 JSON Schema（按文件名缓存）。"""
    path = os.path.join(SCHEMA_DIR, name)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def validate_with_schema(data: Any, schema_name: str = DEFAULT_SCHEMA) -> list[str]:
    """按指定 schema 校验数据；通过返回空列表，否则返回可读错误列表。

    缺少 jsonschema 依赖时降级跳过（返回空列表）。
    """
    try:
        from jsonschema import Draft202012Validator
    except ImportError:  # pragma: no cover - 缺依赖时跳过校验
        return []
    validator = Draft202012Validator(load_schema(schema_name))
    errors: list[str] = []
    for err in validator.iter_errors(data):
        where = "/".join(str(p) for p in err.absolute_path) or "<root>"
        errors.append(f"{where}: {err.message}")
    return errors
