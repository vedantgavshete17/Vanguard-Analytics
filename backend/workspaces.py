"""Keep each registered member's mutable workspace in its own SQLite file."""

from pathlib import Path
from threading import Lock

from backend.database import make_engine, metadata


class Workspaces:
    def __init__(self, owner_engine):
        self.owner_engine = owner_engine
        database = Path(owner_engine.url.database)
        self.directory = database.with_name(database.stem + "-members")
        self.engines = {}
        self.lock = Lock()

    def get(self, member_id):
        if member_id == 0:
            return self.owner_engine
        with self.lock:
            if member_id not in self.engines:
                self.directory.mkdir(parents=True, exist_ok=True)
                engine = make_engine(self.directory / f"{member_id}.sqlite3")
                metadata.create_all(engine)
                self.engines[member_id] = engine
            return self.engines[member_id]

    def for_request(self, request):
        return self.get(request.state.member_id)

    def all(self):
        paths = self.directory.glob("*.sqlite3")
        return [self.owner_engine, *(self.get(int(path.stem)) for path in paths if path.stem.isdecimal())]

    def dispose(self):
        with self.lock:
            for engine in self.engines.values():
                engine.dispose()
            self.engines.clear()
