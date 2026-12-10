import tempfile
import unittest
from pathlib import Path
from database import Connection, Record

class DatabaseTests(unittest.TestCase):
    def test_commit_rollback_and_upsert(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/'test.db')
            with Connection(path) as db:
                db.executescript('CREATE TABLE items (id TEXT PRIMARY KEY,value TEXT);')
                db.execute('INSERT INTO items VALUES (?,?) ON CONFLICT DO NOTHING',('a','first'))
                db.execute('INSERT INTO items VALUES (?,?) ON CONFLICT DO NOTHING',('a','ignored'))
            try:
                with Connection(path) as db:
                    db.execute('UPDATE items SET value=? WHERE id=?',('rollback','a'))
                    raise RuntimeError()
            except RuntimeError:pass
            with Connection(path) as db:
                self.assertEqual(db.execute('SELECT value FROM items').fetchone()[0],'first')
                db.execute('INSERT INTO items VALUES (?,?) ON CONFLICT (id) DO UPDATE SET value=excluded.value',('a','updated'))
            with Connection(path) as db:
                self.assertEqual(db.execute('SELECT value FROM items').fetchone()['value'],'updated')

    def test_postgres_record_access(self):
        row=Record([('id','one'),('value','two')])
        self.assertEqual(row[0],'one')
        self.assertEqual(row['value'],'two')
        self.assertEqual(dict(row),{'id':'one','value':'two'})
