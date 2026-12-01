"""Tipo JSON portable: JSON nativo donde existe y ``LONGTEXT`` en MySQL 5.6.

MySQL 5.6 no tiene el tipo ``JSON`` (llegó en 5.7.8) ni funciones JSON. En MySQL 5.7+ se usa el tipo nativo;
en 5.6 el valor se guarda como texto JSON y se serializa/deserializa en Python. En SQLite y PostgreSQL se mantiene
el tipo ``JSON`` genérico de SQLAlchemy (el mismo que usaba el proyecto antes de soportar 5.6).
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import JSON
from sqlalchemy.dialects import mysql
from sqlalchemy.types import Text, TypeDecorator


class JSONNexora(TypeDecorator):
    """JSON que funciona igual en MySQL 5.6, MySQL 5.7+/8+, MariaDB, PostgreSQL y SQLite."""

    impl = Text
    cache_ok = True

    def __init__(self, none_as_null: bool = False) -> None:
        super().__init__()
        # Igual que sa.JSON: False guarda None como el JSON "null"; True lo guarda como SQL NULL.
        self.none_as_null = none_as_null

    def copy(self, **kw: Any) -> "JSONNexora":
        return JSONNexora(none_as_null=self.none_as_null)

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "mariadb":
            # MariaDB guarda JSON como LONGTEXT (JSON es un alias); no hay tipo nativo que reflejar.
            return dialect.type_descriptor(mysql.LONGTEXT())
        if dialect.name == "mysql":
            version = getattr(dialect, "server_version_info", None)
            if version is None or version < (5, 7):
                # Sin conexión (--sql) se genera el SQL para 5.6, que es el caso conservador.
                return dialect.type_descriptor(mysql.LONGTEXT())
            return dialect.type_descriptor(mysql.JSON(none_as_null=self.none_as_null))
        return dialect.type_descriptor(JSON(none_as_null=self.none_as_null))

    @staticmethod
    def _json_nativo(dialect: Any) -> bool:
        if dialect.name == "mysql":
            version = getattr(dialect, "server_version_info", None)
            return version is not None and version >= (5, 7)
        return dialect.name != "mariadb"

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if self._json_nativo(dialect):
            return value
        if value is None:
            return None if self.none_as_null else "null"
        return json.dumps(value, ensure_ascii=False)

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        if self._json_nativo(dialect) or value is None:
            return value
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        return json.loads(value)

    def compare_against_backend(self, dialect: Any, conn_type: Any) -> bool:
        if dialect.name == "mariadb":
            return isinstance(conn_type, mysql.LONGTEXT)
        if dialect.name == "mysql":
            version = getattr(dialect, "server_version_info", None)
            if version is None or version < (5, 7):
                return isinstance(conn_type, mysql.LONGTEXT)
            return isinstance(conn_type, mysql.JSON)
        return isinstance(conn_type, JSON)
