"""Screenshots of every settings page, the calendar and the to-do window (offscreen), light and dark.

    python tools/settings_shots.py OUT_DIR [--prefix after] [--scale 1|2]

Writes OUT_DIR/<prefix>-<theme>-<page>.png. Not part of the tests; used to review changed screens.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--prefix', default='after')
    ap.add_argument('--scale', default='1')
    ap.add_argument('--themes', default='light,dark')
    args = ap.parse_args(argv)
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    os.environ['QT_SCALE_FACTOR'] = args.scale
    os.environ.setdefault('AGENT_HUB_NO_AUTO_REFRESH', '1')
    os.environ['PYTHON_KEYRING_BACKEND'] = 'keyring.backends.fail.Keyring'
    tmp = tempfile.mkdtemp()
    os.environ['AGENT_HUB_DATA'] = tmp
    for name in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
        os.environ[name] = str(Path(tmp) / name.lower())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from agent_hub.core import HubCore
    from agent_hub.ui import theme
    core = HubCore()
    for name in args.themes.split(','):
        theme.set_standalone(name)
        from agent_hub.ui.settings_dialog import SettingsDialog
        dialog = SettingsDialog(core)
        dialog.resize(1100, 860)
        dialog.show()
        for i, key in enumerate(dialog.page_keys):
            dialog.nav.setCurrentRow(i)
            app.processEvents()
            dialog.grab().save(str(out / f'{args.prefix}-{name}-settings-{key}.png'))
            scroll = dialog.stack.widget(i)
            inner = scroll.widget()
            if inner.height() > scroll.viewport().height() + 40:
                scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
                app.processEvents()
                dialog.grab().save(str(out / f'{args.prefix}-{name}-settings-{key}-end.png'))
        dialog.close()
        try:
            from agent_hub.organizer.links import Organizer
            org = Organizer(Path(tmp) / f'org-{name}')
            today = dt.date.today()
            monday = today - dt.timedelta(days=today.weekday())
            org.create_event({'title': 'Weekly sync', 'start': f'{monday}T10:00:00', 'end': f'{monday}T11:00:00',
                              'rrule': 'FREQ=WEEKLY', 'kind': 'meeting',
                              'conference': 'https://us02web.zoom.us/j/81234567890'})
            org.create_event({'title': 'Focus: write paper', 'start': f'{monday + dt.timedelta(days=1)}T14:00:00',
                              'end': f'{monday + dt.timedelta(days=1)}T16:00:00', 'kind': 'focus'})
            org.add_task({'title': 'Send the slides', 'due': f'{monday + dt.timedelta(days=2)}T09:00', 'tags': ['lab']})
            org.add_task({'title': 'Order samples', 'tags': ['admin']})
            from agent_hub.ui.organizer.calendar_view import CalendarWindow
            from agent_hub.ui.organizer.todo_view import TodoWindow
            cal = CalendarWindow(org)
            cal.resize(1280, 820)
            cal.show()
            cal.set_date(today)
            app.processEvents()
            cal.grab().save(str(out / f'{args.prefix}-{name}-calendar.png'))
            editor = cal.create(dt.datetime.combine(today, dt.time(10)))
            editor.kind_buttons['meeting'].click()
            editor.conference.setText('https://teams.microsoft.com/l/meetup-join/19%3aabc')
            editor.title.setText('Project review')
            app.processEvents()
            editor.grab().save(str(out / f'{args.prefix}-{name}-event-editor.png'))
            editor.reject()
            from agent_hub.ui.organizer.meeting import show_popup
            now = dt.datetime.now().replace(second=0, microsecond=0)
            from agent_hub.organizer import meetings
            popup = show_popup({'kind': 'meeting', 'id': 'x', 'instance': '', 'minutes': 5, 'title': 'Weekly sync',
                                'start': now + dt.timedelta(minutes=5), 'end': now + dt.timedelta(minutes=35),
                                'link': meetings.event_link({'conference': 'https://us02web.zoom.us/j/81234567890'})},
                               sound=False)
            app.processEvents()
            popup.grab().save(str(out / f'{args.prefix}-{name}-meeting-popup.png'))
            popup.close()
            cal.close()
            todo = TodoWindow(org)
            for width in (1280, 1920):
                todo.resize(width, 820)
                todo.show()
                todo.select_view('all')
                app.processEvents()
                todo.grab().save(str(out / f'{args.prefix}-{name}-todo-{width}.png'))
                if hasattr(todo, 'open_details'):
                    todo.tasks.setCurrentRow(0)
                    todo.open_details()
                    app.processEvents()
                    todo.grab().save(str(out / f'{args.prefix}-{name}-todo-{width}-details.png'))
                    todo.close_details()
            todo.close()
        except Exception as exc:                       # an older version without these windows' features
            print('organizer shots skipped:', exc)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
