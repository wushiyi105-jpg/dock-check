"""SQLite 适配器。业务层不导入这里。"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, DateTime, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("DOCK_CHECK_DB", str(ROOT / "data" / "dock-check.db")))


class RevisionConflict(Exception):
    """旧页面拿的 revision 已经过期。"""



class Base(DeclarativeBase):
    pass


class Record(Base):
    __tablename__ = "records"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    status: Mapped[str] = mapped_column(String(16), default="ok")
    fields: Mapped[dict[str, Any]] = mapped_column(JSON)
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


DB_PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)


def init_db() -> None:
    Base.metadata.create_all(engine)


class SqlStore:
    def save(self, kind: str, status: str, fields: dict[str, Any], result: dict[str, Any], record_id: str) -> str:
        with SessionLocal.begin() as db:
            if db.get(Record, record_id) is not None:
                return record_id
            db.add(Record(id=record_id, kind=kind, status=status, fields=fields, result=result))
        return record_id

    def update(self, record_id: str, expected_revision: int, status: str, fields: dict[str, Any],
               result: dict[str, Any]) -> str:
        """BEGIN IMMEDIATE 内校验 revision，避免两个浏览器互相覆盖。"""
        connection = engine.raw_connection()
        try:
            cursor = connection.cursor()
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("SELECT status, fields, result FROM records WHERE id = ?", (record_id,))
            row = cursor.fetchone()
            if row is None:
                raise RevisionConflict(f"记录不存在：{record_id}")
            current = json.loads(row[2]) if isinstance(row[2], str) else row[2]
            revision = int(current.get("revision", 1))
            if revision != int(expected_revision):
                raise RevisionConflict(f"页面已更新（{revision}），请刷新后再提交")
            cursor.execute(
                "UPDATE records SET status = ?, fields = ?, result = ?, updated_at = ? WHERE id = ?",
                (
                    status, json.dumps(fields, ensure_ascii=False),
                    json.dumps(result, ensure_ascii=False),
                    datetime.now(timezone.utc).isoformat(), record_id,
                ),
            )
            connection.commit()
            return record_id
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get(self, record_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(Record, record_id)
            if row is None:
                return None
            return {"id": row.id, "kind": row.kind, "status": row.status, "fields": row.fields,
                    "result": row.result, "created_at": row.created_at.isoformat()}

    def list(self, kind: str, limit: int = 20) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = db.scalars(select(Record).where(Record.kind == kind).order_by(Record.created_at.desc()).limit(limit)).all()
            return [{
                "id": r.id, "status": r.status, "summary": r.result.get("summary", ""),
                "created_at": r.created_at.isoformat(), "mode": r.result.get("mode", ""),
                "state": r.result.get("state", ""), "revision": r.result.get("revision", 1),
                "anomalies": r.result.get("raw", {}).get("anomaly_count", 0),
                "receipt_id": r.result.get("receipt_id", ""),
            } for r in rows]


store = SqlStore()

