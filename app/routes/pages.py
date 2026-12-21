# Read ARCHITECTURE.md before making changes.
"""HTML page routes."""
from pathlib import Path

from flask import Blueprint, Response, render_template, send_from_directory

from app.content import CONTENT
from app.markdown import render_markdown

bp = Blueprint('pages', __name__)
README_PATH = Path(__file__).resolve().parents[2] / 'README.md'


@bp.route('/')
def index():
    """Render the single-page wealth tracker."""
    return render_template('index.html', content=CONTENT)


@bp.route('/favicon.ico')
def favicon():
    """Serve the browser tab icon."""
    static_dir = Path(__file__).resolve().parents[1] / 'static'
    return send_from_directory(static_dir, 'favicon.ico', mimetype='image/vnd.microsoft.icon')


@bp.route('/readme')
def readme():
    """Return the project README as formatted HTML."""
    text = README_PATH.read_text(encoding='utf-8')
    return Response(render_markdown(text), mimetype='text/html')
