# Read ARCHITECTURE.md before making changes.
"""Launch the WealthyExile2 dev server on localhost."""
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path


def open_browser(port):
    time.sleep(1.5)
    webbrowser.open(f'http://127.0.0.1:{port}')


def main():
    root = Path(__file__).parent
    sys.path.insert(0, str(root))
    os.environ.setdefault('FLASK_ENV', 'development')
    os.environ.setdefault('FLASK_DEBUG', '1')

    from app import create_app
    from app.py_port import get_port

    port = get_port()
    if os.environ.get('WERKZEUG_RUN_MAIN') != 'true':
        threading.Thread(target=open_browser, args=(port,), daemon=True).start()

    app = create_app()
    print(f'WealthyExile2 running on http://127.0.0.1:{port}')
    app.run(host='127.0.0.1', port=port, debug=True, use_reloader=True, threaded=True)


if __name__ == '__main__':
    main()
