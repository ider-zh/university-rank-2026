"""PostgreSQL access for the campus workflow.

Two roles are used: `campus_rw` (worker: select/insert/update) and `campus_ro`
(read-only API). Neither role can drop/truncate/delete. Connections are made
through psycopg; DSN values come from config/env and never enter the repo.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

import psycopg

from . import config


def _dsn(role: str) -> str:
    if role == "ro":
        user, password = config.DB_RO_USER, config.DB_RO_PASSWORD
    else:
        user, password = config.DB_RW_USER, config.DB_RW_PASSWORD
    return (
        f"host={config.DB_HOST} port={config.DB_PORT} dbname={config.DB_NAME} "
        f"user={user} password={password}"
    )


@contextmanager
def connect(role: str = "rw") -> Iterator[psycopg.Connection]:
    conn = psycopg.connect(_dsn(role), autocommit=False)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query_all(role: str, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    with connect(role) as conn:
        with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            cur.execute(sql, params)
            return cur.fetchall()
