"""The settings file. Writes are atomic: pulling the plug must not lose a calibration."""

import json
import logging
import os
from pathlib import Path
import threading

log = logging.getLogger(__name__)

CONFIG_FILE = Path.home() / ".motion_studio_config.json"
_lock = threading.RLock()
_failed = set()         # the files that could not be written the last time: whoever tries again every few seconds does not fill the log


def load():
    """Everything that was saved, or an empty dictionary."""
    with _lock:
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            log.warning("cannot read %s, using defaults", CONFIG_FILE)
            return {}
        return data if isinstance(data, dict) else {}


def write(path, text):
    """Replace a file as a whole, or leave the old one as it was. Returns whether that worked."""
    fresh = path.with_suffix(".new")
    try:
        with fresh.open("w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        fresh.replace(path)
    except OSError as error:
        if path not in _failed:
            log.warning("cannot save %s, trying again until it works: %s", path, error)
        _failed.add(path)
        return False
    _failed.discard(path)
    return True


def update(**changes):
    """Save some entries and keep the rest. Returns whether that worked."""
    with _lock:
        return write(CONFIG_FILE, json.dumps(load() | changes, indent=2))
