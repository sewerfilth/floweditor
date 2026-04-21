from __future__ import annotations

import json
import logging

from PySide6.QtCore import QSettings

from floweditor.core.settings import EditorSettings

_SETTINGS_KEY = "editor_settings_json"


_LOG = logging.getLogger(__name__)


def load_editor_settings() -> EditorSettings:
    qs = QSettings()
    raw = qs.value(_SETTINGS_KEY, "")
    if not isinstance(raw, str) or not raw:
        return EditorSettings()
    try:
        data = json.loads(raw)
    except Exception:
        _LOG.debug(
            "Failed to decode editor settings JSON; using defaults", exc_info=True
        )
        return EditorSettings()
    return EditorSettings.from_dict(data if isinstance(data, dict) else {})


def save_editor_settings(settings: EditorSettings) -> None:
    qs = QSettings()
    qs.setValue(_SETTINGS_KEY, json.dumps(settings.to_dict()))
