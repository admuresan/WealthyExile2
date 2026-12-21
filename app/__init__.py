# Read ARCHITECTURE.md before making changes.
"""Flask application factory for WealthyExile2."""
import os
from pathlib import Path

from flask import Flask


def create_app():
    """Create and configure the Flask application."""
    app = Flask(
        __name__,
        static_folder='static',
        template_folder='templates',
    )

    try:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=1,
            x_proto=1,
            x_host=1,
            x_port=1,
            x_prefix=1,
        )
    except ImportError:
        pass

    from app.services.store import cache_dir
    cache_path = cache_dir()
    app.config['INSTANCE_PATH'] = cache_path
    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'wealthyexile2-dev')
    app.config['SESSION_COOKIE_NAME'] = 'wealthyexile2_session'
    app.config['MAX_CONTENT_LENGTH'] = 64 * 1024 * 1024

    from app.routes.pages import bp as pages_bp
    from app.routes.api import bp as api_bp
    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp)

    from app.services.price_scheduler import start_price_scheduler
    start_price_scheduler()
    return app
