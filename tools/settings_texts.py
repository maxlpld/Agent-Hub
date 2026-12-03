"""Dump every user-visible text of the native settings window, page by page (offscreen).

    python tools/settings_texts.py out.json

Each entry: {page, kind, text, tip}. Used for the before / after table of the settings texts and by the tests
(description length, glossary). Runs with the standalone host and an empty data folder.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def collect(dialog) -> list[dict]:
    from PySide6.QtWidgets import (QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QTabWidget)
    out = []
    for i, key in enumerate(dialog.page_keys):
        page = dialog.stack.widget(i)
        title = dialog.pages[i]
        seen = set()

        def add(kind, text, tip=''):
            text = ' '.join(str(text or '').replace('&&', '&').split())
            tip = ' '.join(str(tip or '').split())
            if (kind, text, tip) in seen or not (text or tip):
                return
            seen.add((kind, text, tip))
            out.append({'page': title, 'key': key, 'kind': kind, 'text': text, 'tip': tip})
        for w in page.findChildren(QLabel):
            if w.pixmap() is not None and not w.pixmap().isNull() and not w.text():
                continue
            from PySide6.QtGui import QTextDocument
            doc = QTextDocument()
            doc.setHtml(w.text())
            add('label', doc.toPlainText(), w.toolTip())
        for w in page.findChildren(QAbstractButton):
            add('button' if not w.isCheckable() or type(w).__name__ == 'QPushButton' else 'check', w.text(),
                w.toolTip())
        for w in page.findChildren(QGroupBox):
            add('section', w.title(), w.toolTip())
        for w in page.findChildren(QComboBox):
            for j in range(w.count()):
                add('choice', w.itemText(j), w.toolTip() if j == 0 else '')
        for w in page.findChildren(QLineEdit):
            if w.objectName() == 'hubPath':           # a value (a folder path), not a text to review
                continue
            add('placeholder', w.placeholderText(), w.toolTip())
        for w in page.findChildren(QTabWidget):
            for j in range(w.count()):
                add('tab', w.tabText(j))
    return out


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    os.environ.setdefault('AGENT_HUB_NO_AUTO_REFRESH', '1')
    os.environ['PYTHON_KEYRING_BACKEND'] = 'keyring.backends.fail.Keyring'
    tmp = tempfile.mkdtemp()
    os.environ['AGENT_HUB_DATA'] = tmp
    for name in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
        os.environ[name] = str(Path(tmp) / name.lower())
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from agent_hub.core import HubCore
    from agent_hub.ui.settings_dialog import SettingsDialog
    core = HubCore()
    dialog = SettingsDialog(core)
    texts = collect(dialog)
    from agent_hub import settings_layout
    for e in settings_layout.entries():
        texts.append({'page': e['page'], 'key': e['key'] or '(action)', 'kind': 'registry', 'text': e['label'],
                      'tip': e['help']})
    for p in settings_layout.PAGES:
        texts.append({'page': p['title'], 'key': p['key'], 'kind': 'intro', 'text': p['intro'], 'tip': ''})
    Path(argv[0] if argv else 'settings-texts.json').write_text(json.dumps(texts, indent=1, ensure_ascii=False),
                                                                encoding='utf8')
    dialog.close()
    core.shutdown() if hasattr(core, 'shutdown') else None
    del app
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
