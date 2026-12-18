"""SQL storage for authentication and isolated paper trading workspaces."""

import os
from pathlib import Path

import certifi
from dotenv import load_dotenv
from sqlalchemy import (
    Boolean, CheckConstraint, Column, Float, ForeignKey, Integer, MetaData,
    String, Table, UniqueConstraint, create_engine, event,
)
from sqlalchemy.engine import URL, make_url
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.schema import CreateSchema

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


def upsert(connection, table):
    statement = postgres_insert if connection.dialect.name == "postgresql" else sqlite_insert
    return statement(table)


def lock_workspace(connection):
    """Serialize read-modify-write operations within one workspace transaction."""
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    else:
        key = connection.get_execution_options()["workspace_lock"]
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(%s::bigint)", (key,))


def scoped_engine(engine, schema, member_id):
    return engine.execution_options(schema_translate_map={None: schema}, workspace_lock=member_id)


def initialize(engine, *, member=False):
    if engine.dialect.name == "sqlite":
        metadata.create_all(engine)
        return
    schema = engine.get_execution_options()["schema_translate_map"][None]
    with engine.begin() as connection:
        lock_workspace(connection)
        connection.execute(CreateSchema(schema, if_not_exists=True))
        tables = [t for t in metadata.sorted_tables if not member or t.name not in
                  {"owner_credentials", "member_credentials", "login_session"}]
        metadata.create_all(connection, tables=tables)


def postgres_engine(value, namespace="vanguard"):
    url = make_url(value)
    if url.get_backend_name() not in {"postgres", "postgresql"} or not url.host:
        raise ValueError("Provide a Postgres connection URL with a hostname")
    url = url.set(drivername="postgresql+psycopg")
    if url.host not in {"localhost", "127.0.0.1", "::1"}:
        url = url.update_query_dict({"sslmode": "verify-full", "sslrootcert": certifi.where()})
    engine = create_engine(
        url, pool_pre_ping=True, pool_size=4, max_overflow=2, pool_timeout=15,
        hide_parameters=True, connect_args={"connect_timeout": 10, "prepare_threshold": None},
    )
    return scoped_engine(engine, namespace, 0)


def default_engine():
    if os.getenv("DATABASE_URL"):
        return postgres_engine(os.environ["DATABASE_URL"], os.getenv("VANGUARD_DB_SCHEMA", "vanguard"))
    path = os.getenv("VANGUARD_DB_PATH", "data/vanguard.sqlite3")
    return make_engine(ROOT / path)
