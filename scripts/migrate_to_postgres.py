"""One-time, idempotent import of saved SQLite records into PostgreSQL."""
import os
import sqlite3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app

TABLES = ('events', 'event_mailboxes', 'mail_refs', 'cursors', 'alerts', 'assignments', 'analysis_state')


def migrate():
    if not os.getenv('DATABASE_URL'):
        raise SystemExit('Set DATABASE_URL in .env before importing.')
    source = Path(app.DB).resolve()
    if not source.is_file():
        raise SystemExit('Local SQLite database does not exist.')
    app.init_db(reset_interrupted=False)
    # One transaction for the import. Existing cloud rows take precedence.
    local = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
    try:
        with app.connect() as target:
            for table in TABLES:
                rows = local.execute('SELECT * FROM ' + table)
                columns = [column[0] for column in rows.description]
                query = 'INSERT INTO ' + table + ' (' + ','.join(columns) + ') VALUES (' + ','.join('?' for _ in columns) + ') ON CONFLICT DO NOTHING'
                count = 0
                for row in rows:
                    count += target.execute(query, row).rowcount
                print(table + ': ' + str(count) + ' rows imported')
    finally:
        local.close()


if __name__ == '__main__':
    try:
        migrate()
    except Exception as error:
        print('Import failed (' + type(error).__name__ + '). Check the connection and retry; no connection secrets were logged.', file=sys.stderr)
        sys.exit(1)
