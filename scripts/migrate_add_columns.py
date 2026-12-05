"""Идемпотентные миграции схемы для СУЩЕСТВУЮЩИХ баз (SQLite dev / PostgreSQL).

init_db() делает create_all: на свежей базе все колонки уже есть. На базе,
созданной более ранней версией, новые колонки не появятся сами - и запросы
упадут с "no such column". Скрипт добавляет недостающее и ничего не делает,
если колонки на месте.

Запуск: python scripts/migrate_add_columns.py
"""
import asyncio
import sys
from pathlib import Path

from sqlalchemy import inspect, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.db.engine import get_engine  # type: ignore[attr-defined]

# (таблица, колонка, DDL-тип) - в порядке появления в проекте
COLUMNS: list[tuple[str, str, str]] = [
    ("hitl_queue", "comment", "TEXT"),          # обратная связь ревьюера (NLP-2026)
    ("decisions_cache", "situation", "TEXT"),   # текст ситуации для журнала/чата
    ("decisions_cache", "trace_json", "TEXT"),  # трейс рассуждений агентов
    ("decisions_cache", "chat_json", "TEXT"),  # готовая беседа команды
]


async def apply() -> list[str]:
    engine = get_engine()
    applied: list[str] = []
    async with engine.begin() as conn:
        for table, column, ddl_type in COLUMNS:
            existing = await conn.run_sync(
                lambda sync_conn, t=table: [c["name"] for c in inspect(sync_conn).get_columns(t)]
            )
            if column in existing:
                continue
            is_sqlite = engine.dialect.name == "sqlite"
            clause = f'ALTER TABLE {table} ADD COLUMN "{column}" {ddl_type}'
            if not is_sqlite:
                clause = f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS "{column}" {ddl_type}'
            await conn.execute(text(clause))
            applied.append(f"{table}.{column}")
    await engine.dispose()
    return applied


if __name__ == "__main__":
    added = asyncio.run(apply())
    print("Миграция: добавлены колонки " + (", ".join(added) if added else "- схема уже актуальна"))
