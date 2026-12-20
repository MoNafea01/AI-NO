"""Column types that behave the same on PostgreSQL and SQLite."""

from datetime import timezone

from sqlalchemy import JSON, DateTime, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import TypeDecorator

from app.core.ids import parse_id

JsonB = JSONB().with_variant(JSON(), "sqlite")


class IdType(TypeDecorator):
    """A UUID stored natively where possible and always a ``str`` in Python."""

    impl = Uuid(as_uuid=False)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        parsed = parse_id(value)
        if parsed is None:
            raise ValueError(f"Not a valid id: {value!r}")
        return parsed


class UtcDateTime(TypeDecorator):
    """An aware UTC datetime; SQLite has no time zones, so it stores plain UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and dialect.name == "sqlite" and value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
