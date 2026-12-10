"""Database connections shared by the local server and Streamlit app."""
import sqlite3


class Record(dict):
    def __getitem__(self, key):
        return list(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def record_factory(cursor):
    names = [column.name for column in cursor.description] if cursor.description else []
    return lambda values: Record(zip(names, values))


class Connection:
    def __init__(self, path, url=''):
        self.postgres = bool(url)
        if url:
            import psycopg
            self.raw = psycopg.connect(url, row_factory=record_factory, connect_timeout=15)
        else:
            self.raw = sqlite3.connect(path, timeout=30)
            self.raw.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        # Application queries use ? placeholders; values are never interpolated.
        if self.postgres:
            sql = sql.replace('?', '%s')
        return self.raw.execute(sql, params)

    def executescript(self, sql):
        for statement in sql.split(';'):
            if statement.strip() and not (self.postgres and statement.strip().startswith('PRAGMA')):
                self.execute(statement)

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        try:
            self.raw.rollback() if kind else self.raw.commit()
        finally:
            self.raw.close()
