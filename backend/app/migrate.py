"""Light auto-migration used at start-up (no Alembic needed for simple upgrades)."""
import logging

from .database import Base, engine

log = logging.getLogger("rn.migrate")


def migrate_columns():
    """Light auto-migration: add any new columns to existing tables (SQLite & PostgreSQL).
    New tables are created by create_all(); columns are never dropped or changed."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl_type = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    val = col.default.arg
                    if isinstance(val, bool):
                        val = ("1" if val else "0") if engine.dialect.name == "sqlite" else ("TRUE" if val else "FALSE")
                    elif isinstance(val, (int, float)):
                        val = str(val)
                    else:
                        val = "'" + str(val).replace("'", "''") + "'"
                    default = f" DEFAULT {val}"
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" {ddl_type}{default}'))
                log.info("Added column %s.%s", table.name, col.name)
