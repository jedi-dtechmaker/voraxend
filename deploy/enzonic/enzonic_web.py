"""Run the dashboard behind one explicitly configured Enzonic tunnel peer."""

import os
from pathlib import Path

from dotenv import load_dotenv

from gateway import TunnelGateway


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    load_dotenv(root / '.env', override=False)
    host = os.environ.get('VORAX_PUBLIC_HOST', '')
    peer = os.environ.get('VORAX_PROXY_IP', '')
    port = int(os.environ.get('SERVER_PORT') or os.environ['PORT'])

    from sellbird.dashboard import app
    import uvicorn

    gateway = TunnelGateway(app, public_host=host, proxy_ip=peer)
    print('Private dashboard gateway starting; direct connections are refused.', flush=True)
    uvicorn.run(gateway, host='0.0.0.0', port=port, proxy_headers=False,
                access_log=False, server_header=False, date_header=False, log_level='warning')


if __name__ == '__main__':
    main()
