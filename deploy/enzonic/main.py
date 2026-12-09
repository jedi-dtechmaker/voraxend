"""Start Voraxend and its optional protected Enzonic dashboard gateway."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv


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

    if row is None:
        raise SystemExit('The migrated database does not contain a sending state. Refusing startup.')

    state = 'paused' if row[0] else 'enabled by the operator'
    print(f'Migration verified; sending is {state}. Starting Voraxend.', flush=True)
    load_dotenv(root / '.env', override=False)
    from sellbird.main import main as run_engine

    host = os.environ.get('VORAX_PUBLIC_HOST', '')
    peer = os.environ.get('VORAX_PROXY_IP', '')
    web_path = root / ('enzonic_web.py' if host and peer else 'probe.py')
    web = None
    try:
        if web_path.is_file():
            web = subprocess.Popen([sys.executable, '-u', str(web_path)], cwd=root)
            if not (host and peer):
                print('Public connection probe started; the dashboard is not enabled.', flush=True)
        else:
            print('Dashboard gateway is missing; the agent will run without it.', flush=True)
        run_engine()
    finally:
        if web is not None and web.poll() is None:
            web.terminate()
            try:
                web.wait(timeout=5)
            except subprocess.TimeoutExpired:
                web.kill()
                web.wait()


if __name__ == '__main__':
    main()
