# Read ARCHITECTURE.md before making changes.
"""Main launcher. Port comes from ssh/deploy_config.json or SERVER_PORT."""
import json
import os
from pathlib import Path

from app import create_app


def get_port():
    """Return the configured listen port."""
    port = os.environ.get('SERVER_PORT')
    if port:
        return int(port)
    config_path = Path(__file__).parent / 'ssh' / 'deploy_config.json'
    if config_path.exists():
        try:
            with open(config_path, 'r', encoding='utf-8') as handle:
                return int(json.load(handle).get('server_port', 6012))
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            pass
    return 6012


if __name__ == '__main__':
    app = create_app()
    port = int(os.environ.get('PORT') or get_port())
    dev_mode = os.environ.get('FLASK_ENV') != 'production' and os.environ.get('PRODUCTION') != 'true'
    if dev_mode:
        print(f'WealthyExile2 running on http://127.0.0.1:{port}')
        app.run(host='127.0.0.1', port=port, debug=True, threaded=True)
    else:
        host = os.environ.get('HOST', '0.0.0.0')
        print(f'WealthyExile2 production on http://{host}:{port}')
        app.run(host=host, port=port, debug=False, threaded=True)
