"""Server-side login sessions. Only a digest of the browser token is stored."""
import hashlib
import secrets
import time

from sqlalchemy import Boolean, Column, Float, Integer, String, Table, delete, insert, select, update

from backend.database import metadata

sessions = Table(
    "login_session", metadata,
    Column("digest", String(64), primary_key=True),
    Column("realm", String(40), nullable=False),
    Column("member_id", Integer, nullable=False, index=True),
    Column("expires", Float, nullable=False, index=True),
    Column("briefing", Boolean, nullable=False),
)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class SessionStore:
    def __init__(self, engine, realm):
        self.engine = engine
        self.realm = realm

    def issue(self, member_id, duration, previous):
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.engine.begin() as conn:
            conn.execute(delete(sessions).where(sessions.c.expires <= now))
            if previous:
                conn.execute(delete(sessions).where(
                    sessions.c.digest == digest(previous), sessions.c.realm == self.realm))
            conn.execute(insert(sessions).values(
                digest=digest(token), realm=self.realm, member_id=member_id,
                expires=now + duration, briefing=True,
            ))
        return token

    def resolve(self, token, dashboard=False):
        if not token or len(token) != 43:
            return None
        filters = (sessions.c.digest == digest(token), sessions.c.realm == self.realm,
                   sessions.c.expires > time.time())
        with self.engine.begin() as conn:
            if dashboard:
                member = conn.scalar(update(sessions).where(*filters, sessions.c.briefing)
                                     .values(briefing=False).returning(sessions.c.member_id))
                if member is not None:
                    return (member, True)
            member = conn.scalar(select(sessions.c.member_id).where(*filters))
            return (member, False) if member is not None else None

    def logout(self, token):
        with self.engine.begin() as conn:
            conn.execute(delete(sessions).where(
                sessions.c.digest == digest(token), sessions.c.realm == self.realm))
