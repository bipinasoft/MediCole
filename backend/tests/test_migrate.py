"""Auto-migration adds new columns to an old database without losing data."""
import sqlalchemy as sa


def test_migrate_adds_missing_columns(tmp_path, monkeypatch):
    from app import migrate
    from app.database import Base
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as c:   # an "old" shops table with only a few columns and one row
        c.execute(sa.text("CREATE TABLE shops (id VARCHAR(36) PRIMARY KEY, name VARCHAR(200), code VARCHAR(20))"))
        c.execute(sa.text("INSERT INTO shops (id, name, code) VALUES ('s1', 'Old Shop', 'OLD')"))
    monkeypatch.setattr(migrate, "engine", eng)
    migrate.migrate_columns()
    migrate.migrate_columns()   # running twice is harmless
    cols = {c["name"] for c in sa.inspect(eng).get_columns("shops")}
    expected = {c.name for c in Base.metadata.tables["shops"].columns}
    assert expected <= cols
    with eng.connect() as c:
        row = c.execute(sa.text("SELECT name, plan, bill_lock_hours, loyalty_enabled FROM shops")).one()
    assert row == ("Old Shop", "PRO", 24, 0)
