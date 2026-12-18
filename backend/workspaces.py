"""Keep each registered member's mutable workspace in its own SQLite file or PostgreSQL schema."""

from pathlib import Path
from threading import Lock

from sqlalchemy import select

from backend.database import initialize, make_engine, scoped_engine
from backend.owner_credentials import member_credentials


class Workspaces:
    def __init__(self, owner_engine):
        self.owner_engine = owner_engine
        self.postgres = owner_engine.dialect.name == "postgresql"
        database = Path(owner_engine.url.database or "workspace")
        self.directory = database.with_name(database.stem + "-members")
        self.engines = {}
        self.lock = Lock()

    def get(self, member_id):
        if member_id == 0:
            return self.owner_engine
        with self.lock:
            if member_id not in self.engines:
                self.directory.mkdir(parents=True, exist_ok=True)
                if self.postgres:
                    root = self.owner_engine.get_execution_options()["schema_translate_map"][None]
                    engine = scoped_engine(self.owner_engine, f"{root}_member_{member_id}", member_id)
                else:
                    engine = make_engine(self.directory / f"{member_id}.sqlite3")
                initialize(engine, member=True)
                self.engines[member_id] = engine
            return self.engines[member_id]

    def for_request(self, request):
        return self.get(request.state.member_id)

    def all(self):
        if self.postgres:
            with self.owner_engine.connect() as connection:
                ids = connection.scalars(select(member_credentials.c.id)).all()
            return [self.owner_engine, *(self.get(member_id) for member_id in ids)]
        paths = self.directory.glob("*.sqlite3")
        return [self.owner_engine, *(self.get(int(path.stem)) for path in paths if path.stem.isdecimal())]

    def dispose(self):
        with self.lock:
            if not self.postgres:  # Postgres schemas share the owner connection pool.
                for engine in self.engines.values():
                    engine.dispose()
            self.engines.clear()
