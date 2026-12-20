# Read ARCHITECTURE.md before making changes.
"""Shared port lookup for launch scripts."""
import json
import os
from pathlib import Path


def get_port():
    """Return the configured listen port."""
    port = os.environ.get('SERVER_PORT')
    if port:
        return int(port)
    config_path = Path(__file__).resolve().parent.parent / 'ssh' / 'deploy_config.json'
    if config_path.exists():
        try:
            with open(config_path, 'r', encoding='utf-8') as handle:
                return int(json.load(handle).get('server_port', 6012))
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            pass
    return 6012
