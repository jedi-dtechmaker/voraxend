"""Start Voraxend on Enzonic after checking that the migrated queue is paused.

Upload this file as ``main.py`` in the server's project root. Sending must be
explicitly resumed by the operator after the hosted dashboard is available.
"""

import os
import sqlite3
import subprocess
import sys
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

    probe_path = root / 'probe.py'
    probe = None
    try:
        if probe_path.is_file():
            probe = subprocess.Popen([sys.executable, '-u', str(probe_path)], cwd=root)
            print('Public connection probe started; the dashboard is not enabled.', flush=True)
        run_engine()
    finally:
        if probe is not None and probe.poll() is None:
            probe.terminate()
            try:
                probe.wait(timeout=5)
            except subprocess.TimeoutExpired:
                probe.kill()
                probe.wait()


if __name__ == '__main__':
    main()
