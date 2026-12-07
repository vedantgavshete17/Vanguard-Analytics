"""Local SQLite persistence for the single-user workspace."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import (
    Boolean, CheckConstraint, Column, Float, ForeignKey, Integer, MetaData,
    String, Table, UniqueConstraint, create_engine, event,
)
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
metadata = MetaData()

watchlist = Table("watchlist", metadata, Column("symbol", String, primary_key=True))
positions = Table(
    "position", metadata,
    Column("id", Integer, primary_key=True),
    Column("symbol", String, nullable=False),
    Column("quantity", Float, nullable=False),
    Column("average_cost", Float, nullable=False),
    CheckConstraint("quantity > 0 AND average_cost > 0"),
)
paper_trades = Table(
    "paper_trade", metadata,
    Column("id", Integer, primary_key=True),
    Column("request_id", String, nullable=False, unique=True),
    Column("symbol", String, nullable=False),
    Column("side", String, nullable=False),
    Column("quantity", Integer, nullable=False),
    Column("price", Float, nullable=False),
    Column("as_of", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("realized_pl", Float),
    CheckConstraint("side IN ('buy', 'sell') AND quantity > 0 AND price > 0"),
)
alerts = Table(
    "alert", metadata,
    Column("id", Integer, primary_key=True),
    Column("symbol", String, nullable=False),
    Column("direction", String, nullable=False),
    Column("threshold", Float, nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("last_as_of", String),
    Column("last_matched", Boolean),
    CheckConstraint("direction IN ('above', 'below') AND threshold > 0"),
    sqlite_autoincrement=True,
)
alert_events = Table(
    "alert_event", metadata,
    Column("id", Integer, primary_key=True),
    Column("alert_id", ForeignKey("alert.id", ondelete="CASCADE"), nullable=False),
    Column("triggered_at", String, nullable=False),
    Column("observed_as_of", String, nullable=False),
    Column("observed_price", Float, nullable=False),
    UniqueConstraint("alert_id", "observed_as_of"),
)


def make_engine(path):
    engine = create_engine(URL.create("sqlite", database=str(path)))

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys = ON")

    return engine


def default_engine():
    path = os.getenv("VANGUARD_DB_PATH", "data/vanguard.sqlite3")
    return make_engine(ROOT / path)
