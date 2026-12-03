import os
import sqlite3
from contextlib import contextmanager, closing
from pathlib import Path
from urllib.parse import urlparse

import certifi
from cryptography.fernet import Fernet

SQLITE_PATH = Path(__file__).with_name("meetings.db")
POSTGRES_TABLE = "meeting_assistant.meetings"


class MeetingStore:
    def __init__(self, database_url, encryption_key):
        self.database_url = database_url
        self.table = POSTGRES_TABLE if database_url else "meetings"
        self.placeholder = "%s" if database_url else "?"
        self.cipher = Fernet(encryption_key.encode()) if encryption_key else None

    @contextmanager
    def connect(self):
        if self.database_url:
            import psycopg
            from psycopg.rows import dict_row

            host = urlparse(self.database_url).hostname or ""
            root_cert = certifi.where()
            if host.endswith((".pooler.supabase.com", ".supabase.co")):
                root_cert = str(Path(__file__).with_name("supabase") / "root-ca.crt")
            with psycopg.connect(
                self.database_url, sslmode="verify-full",
                sslrootcert=os.getenv("DATABASE_SSL_ROOT_CERT", root_cert),
                connect_timeout=7, row_factory=dict_row,
            ) as db:
                yield db
            return

        with closing(sqlite3.connect(SQLITE_PATH)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""
                CREATE TABLE IF NOT EXISTS meetings (
                    id INTEGER PRIMARY KEY, title TEXT NOT NULL, transcript TEXT NOT NULL,
                    summary TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            yield db

    def encode(self, value):
        return self.cipher.encrypt(value.encode()).decode() if self.cipher else value

    def decode(self, value):
        return self.cipher.decrypt(value.encode()).decode() if self.cipher else value

    def format_row(self, row, fields):
        result = dict(row)
        for key in fields:
            result[key] = self.decode(result[key])
        if self.database_url:
            from datetime import UTC

            result["created"] = result["created"].astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
        return result

    def list(self):
        with self.connect() as db:
            rows = db.execute(f"SELECT id, title, created FROM {self.table} ORDER BY id DESC")
            return [self.format_row(row, ("title",)) for row in rows]

    def save(self, title, transcript, summary):
        values = tuple(self.encode(value) for value in (title, transcript, summary))
        placeholders = ", ".join([self.placeholder] * 3)
        with self.connect() as db:
            row = db.execute(
                f"INSERT INTO {self.table} (title, transcript, summary) VALUES ({placeholders}) RETURNING id",
                values,
            ).fetchone()
            return row["id"]

    def get(self, meeting_id):
        with self.connect() as db:
            row = db.execute(
                f"SELECT * FROM {self.table} WHERE id = {self.placeholder}", (meeting_id,)
            ).fetchone()
            return self.format_row(row, ("title", "transcript", "summary")) if row else None

    def delete(self, meeting_id):
        with self.connect() as db:
            return db.execute(
                f"DELETE FROM {self.table} WHERE id = {self.placeholder}", (meeting_id,)
            ).rowcount == 1
