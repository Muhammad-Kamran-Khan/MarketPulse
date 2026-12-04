from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import database_url


def connect():
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is not installed. Run: pip install -e '.[dev]'") from exc
    return psycopg.connect(database_url())


def execute_sql_file(connection, path: str | Path) -> None:
    sql = Path(path).read_text(encoding="utf-8")
    # psycopg uses the simple-query protocol for multi-statement scripts without parameters.
    connection.execute(sql, prepare=False)


def fetch_one(connection, query: str, params: tuple[Any, ...] | None = None):
    return connection.execute(query, params or ()).fetchone()
