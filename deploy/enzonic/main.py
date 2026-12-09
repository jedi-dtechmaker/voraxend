"""Start Voraxend on Enzonic after checking that the migrated queue is paused.

Upload this file as ``main.py`` in the server's project root. Sending must be
explicitly resumed by the operator after the hosted dashboard is available.
"""

import os
import sqlite3
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parent
    os.chdir(root)
    required = (root / '.env', root / 'sellbird.local.yaml', root / 'data' / 'sellbird.db')
    if not all(path.is_file() for path in required):
        raise SystemExit('Migration files missing. Extract the private migration archive into the project root.')

    db_uri = (root / 'data' / 'sellbird.db').as_uri() + '?mode=ro'
    try:
        with sqlite3.connect(db_uri, uri=True) as db:
            row = db.execute("SELECT value FROM settings WHERE key = 'sending_paused'").fetchone()
    except sqlite3.Error:
        raise SystemExit('Cannot read the migrated database. Check the uploaded archive.') from None

    if not row or not row[0]:
        raise SystemExit('Sending is not paused. Review the queue before starting this migration launcher.')

    print('Migration verified; sending is paused. Starting Voraxend.', flush=True)
    from sellbird.main import main as run_engine

    run_engine()


if __name__ == '__main__':
    main()
