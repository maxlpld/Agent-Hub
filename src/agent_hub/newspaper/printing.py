"""Printing the edition — on the engine's computer, or on a paired desktop.

* Printers are listed through CUPS (``lpstat``) on Linux and macOS, and with PowerShell's ``Get-Printer`` on
  Windows. Printing uses ``lp`` with the chosen printer, copies, duplex and paper size (Windows: the system's
  print verb, which uses the printer's own defaults for duplex).
* Where it prints: (a) the engine prints itself (the server sees the printer through CUPS, e.g. a network printer at
  home); (b) a paired desktop prints: the engine prepares the PDF and, at the print time, a paired desktop app that
  said it can print (``Devices.announce``) receives a ``newspaper.print`` event and prints locally. With no such
  device online, the edition is printed when one comes online later the same day, or skipped (a setting).
* Scheduled printing is a local action the user set up once in settings; it sends nothing away, so it needs no
  daily approval card. The settings page says what is printed and when.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ONLINE_SECONDS = 150          # a desktop that announced itself within this time counts as online


def list_printers(run=subprocess.run, platform: str = sys.platform) -> dict:
    """{'printers': [names], 'default': name, 'status': {name: text}, 'system': 'cups' | 'windows' | '',
    'error': '' (a sentence that says what is wrong and how to fix it)}"""
    if platform == 'win32':
        try:
            r = run(['powershell', '-NoProfile', '-Command', 'Get-Printer | Select-Object -ExpandProperty Name'],
                    capture_output=True, text=True, timeout=20)
            names = [n.strip() for n in r.stdout.splitlines() if n.strip()]
            return {'printers': names, 'default': '', 'status': {}, 'system': 'windows',
                    'error': '' if r.returncode == 0 else explain((r.stderr or '')[-200:], platform=platform)}
        except (OSError, subprocess.SubprocessError) as exc:
            return {'printers': [], 'default': '', 'status': {}, 'system': 'windows', 'error': explain(exc, platform=platform)}
    if not shutil.which('lpstat') and run is subprocess.run:
        return {'printers': [], 'default': '', 'status': {}, 'system': '', 'error': explain('no lpstat', platform=platform)}
    try:
        # is the printing service there at all? (with no server, ``lpstat -e`` lists nothing and still succeeds)
        sched = run(['lpstat', '-r'], capture_output=True, text=True, timeout=20)
        said = ((sched.stdout or '') + (sched.stderr or '')).lower()
        if 'not running' in said or 'unable to connect' in said or (sched.returncode != 0 and 'running' not in said):
            return {'printers': [], 'default': '', 'status': {}, 'system': 'cups',
                    'error': explain('scheduler is not running', platform=platform)}
        r = run(['lpstat', '-e'], capture_output=True, text=True, timeout=20)
        names = [n.strip() for n in r.stdout.splitlines() if n.strip()]
        d = run(['lpstat', '-d'], capture_output=True, text=True, timeout=20)
        default = d.stdout.split(':', 1)[1].strip() if ':' in d.stdout and 'no system default' not in d.stdout else ''
        status = {}
        try:
            st = run(['lpstat', '-p'], capture_output=True, text=True, timeout=20)
            status = parse_status(st.stdout)
        except (OSError, subprocess.SubprocessError):
            pass
        error = ''
        if r.returncode != 0:
            error = explain((r.stderr or r.stdout or '')[-300:], platform=platform)
        elif not names:
            error = explain('no printers', platform=platform)
        return {'printers': names, 'default': default, 'status': status, 'system': 'cups', 'error': error}
    except (OSError, subprocess.SubprocessError) as exc:
        return {'printers': [], 'default': '', 'status': {}, 'system': 'cups', 'error': explain(exc, platform=platform)}


def parse_status(text: str) -> dict:
    """``lpstat -p`` lines as {printer: 'ready' | 'printing' | 'paused' | the line}."""
    out = {}
    for line in str(text or '').splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == 'printer':
            name, rest = parts[1], ' '.join(parts[2:]).lower()
            out[name] = ('printing' if 'printing' in rest or 'now printing' in rest else
                         'paused' if 'disabled' in rest or 'paused' in rest or 'stopped' in rest else
                         'ready' if 'idle' in rest else rest[:80])
    return out


# ------------------------------------------------------------------ clear messages instead of raw errors (0.14)
def deployment() -> str:
    """'container' (Docker), 'server' (a Linux service) or 'desktop'."""
    try:
        from ..engine.selfupdate import where
        return where()
    except Exception:
        return 'desktop'


DOCKER_FIX = ('On the server, get the new Docker setup (your data is kept): curl -fsSL '
              'https://github.com/maxlpld/Agent-Hub/releases/latest/download/install.sh | sudo bash -s -- --docker')


def fix_cups(platform: str = sys.platform) -> str:
    where = deployment()
    if where == 'container':
        return ('Install CUPS on the server (sudo apt install cups, then add the printer, for example with '
                'sudo lpadmin -d <printer>) and use the current Docker setup, which connects Mona to it: ' + DOCKER_FIX)
    if platform == 'darwin':
        return 'macOS has CUPS built in: add the printer in System Settings › Printers & Scanners.'
    if platform.startswith('linux'):
        return 'Install it with: sudo apt install cups cups-client (then add the printer in the system settings).'
    return ''


def explain(error, printer: str = '', platform: str = sys.platform) -> str:
    """A raw printing error as a sentence: what is wrong and how to fix it."""
    text = str(error or '').strip()
    low = text.lower()
    if not text:
        return ''
    if ("no such file or directory: 'lp'" in low or 'no lpstat' in low or "'lpstat'" in low or
            (isinstance(error, FileNotFoundError) and platform != 'win32')):
        return 'The printing software (CUPS) is not installed where Mona runs. ' + fix_cups(platform)
    if ('unable to connect' in low or 'scheduler is not running' in low or 'connection refused' in low or
            'cups.sock' in low or 'bad file descriptor' in low or 'not responding' in low or
            ('scheduler' in low and 'not' in low)):
        hint = (' The container reaches the server\'s CUPS through /run/cups/cups.sock: ' + DOCKER_FIX
                if deployment() == 'container' else ' Start it with: sudo systemctl enable --now cups')
        return 'The printing service (CUPS) cannot be reached.' + hint
    if 'no default destination' in low or 'no system default' in low:
        return ('No printer is chosen and the system has no default printer: choose one under Printer (or set a '
                'default with: sudo lpadmin -d <printer>).')
    if 'does not exist' in low or 'unknown destination' in low or 'not found' in low and printer:
        return (f'The printer "{printer}" is not known to CUPS any more (renamed or removed): choose it again under '
                'Printer, or press Refresh printers.')
    if 'no printers' in low or 'no destinations added' in low:
        return 'CUPS runs but has no printer: add yours (CUPS finds network printers by itself on most networks).'
    if 'disabled' in low or 'paused' in low or 'stopped' in low:
        return f'The printer {printer or ""} is paused in CUPS: resume it (sudo cupsenable {printer or "<printer>"}).'
    if 'no pdf renderer' in low or 'weasyprint' in low:
        return text
    return f'Printing failed: {text[:300]}'


def check(conf: dict, run=subprocess.run, platform: str = sys.platform) -> dict:
    """Everything Settings › Daily Paper › Printing shows: PDF renderer, CUPS client and server, the printers,
    the chosen one, and what to do when something is missing."""
    from . import render
    info = render.renderer_info()
    found = list_printers(run=run, platform=platform)
    chosen = conf.get('printer', '')
    client = platform == 'win32' or bool(shutil.which('lp') and shutil.which('lpstat')) or run is not subprocess.run
    reachable = bool(found.get('system')) and not (found.get('error') and 'cannot be reached' in found['error']) and \
        not (found.get('error') and 'not installed' in found['error'])
    target = chosen or found.get('default', '')
    state = found.get('status', {}).get(target, '') if target else ''
    problems = []
    if not info['renderer']:
        problems.append('No PDF renderer: WeasyPrint ' + (info['weasyprint_error'] or 'is missing') + '.')
    elif info['renderer'] == 'chromium' and info['weasyprint_error']:
        problems.append('WeasyPrint ' + info['weasyprint_error'] + ' (headless Chromium is used instead).')
    if found.get('error'):
        problems.append(found['error'])
    if chosen and found.get('printers') and chosen not in found['printers']:
        problems.append(explain('does not exist', chosen, platform))
    if not chosen and not found.get('default') and found.get('printers'):
        problems.append(explain('no default destination', '', platform))
    if state == 'paused':
        problems.append(explain('paused', target, platform))
    return {'deployment': deployment(), 'platform': platform, 'renderer': info['renderer'],
            'weasyprint': info['weasyprint'], 'weasyprint_error': info['weasyprint_error'], 'chromium': info['chromium'],
            'cups_client': client, 'cups_server': reachable, 'printers': found.get('printers', []),
            'default': found.get('default', ''), 'status': found.get('status', {}), 'selected': chosen,
            'selected_state': state, 'printers_error': found.get('error', ''), 'problems': problems,
            'color': conf.get('print_color', True)}


def lp_command(path: Path, printer: str, copies: int = 1, duplex: bool = True, paper: str = 'A4',
               color: bool = True) -> list[str]:
    cmd = ['lp']
    if printer:
        cmd += ['-d', printer]
    cmd += ['-n', str(max(1, min(10, int(copies)))),
            '-o', 'sides=two-sided-long-edge' if duplex else 'sides=one-sided',
            '-o', 'media=' + ('A4' if paper == 'A4' else 'Letter')]
    # 0.14: colour or black and white (the IPP option, and the older driver option printers like Epson's read)
    cmd += ['-o', 'print-color-mode=color'] if color else ['-o', 'print-color-mode=monochrome', '-o', 'ColorModel=Gray']
    cmd += ['-t', 'The Daily Paper', str(path)]
    return cmd


def print_file(path: Path, conf: dict, run=subprocess.run, platform: str = sys.platform) -> dict:
    """Sends ``path`` (a PDF) to the chosen printer. {'ok', 'command', 'output'}"""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError('nothing to print')
    if platform == 'win32':
        cmd = ['powershell', '-NoProfile', '-Command',
               f"Start-Process -FilePath '{path}' -Verb PrintTo -ArgumentList '\"{conf.get('printer', '')}\"' -Wait"]
    else:
        cmd = lp_command(path, conf.get('printer', ''), conf.get('copies', 1), conf.get('duplex', True),
                         conf.get('paper', 'A4'), conf.get('print_color', True))
    try:
        r = run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:           # no lp at all: say so, do not raise
        return {'ok': False, 'command': cmd[0], 'output': '', 'error': explain(exc, conf.get('printer', ''), platform)}
    out = (r.stdout or r.stderr or '').strip()[-300:]
    error = ''
    if r.returncode != 0:
        error = _service_down(run, platform) or explain(out or f'exit code {r.returncode}', conf.get('printer', ''),
                                                        platform)
    return {'ok': r.returncode == 0, 'command': cmd[0], 'output': out, 'error': error}


def _service_down(run, platform: str) -> str:
    """After a failed print: is the printing service there at all? (Then that is the cause, whatever lp said.)"""
    if platform == 'win32':
        return ''
    try:
        sched = run(['lpstat', '-r'], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ''
    said = ((sched.stdout or '') + (sched.stderr or '')).lower()
    if 'not running' in said or 'unable to connect' in said or 'not responding' in said:
        return explain('scheduler is not running', platform=platform)
    return ''


TEST_PAGE = ('The Daily Paper — test page\n\nIf you can read this, Mona can print the Daily Paper on this '
             'printer.\nPrinter: {printer}\nPaper: {paper}, duplex: {duplex}, copies: {copies}, colour: {color}\n')


def test_page(conf: dict, run=subprocess.run, platform: str = sys.platform) -> dict:
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf8') as f:
        f.write(TEST_PAGE.format(printer=conf.get('printer') or '(default)', paper=conf.get('paper', 'A4'),
                                 duplex='on' if conf.get('duplex', True) else 'off', copies=conf.get('copies', 1),
                                 color='on' if conf.get('print_color', True) else 'off'))
        name = f.name
    try:
        if platform == 'win32':
            cmd = ['powershell', '-NoProfile', '-Command',
                   f"Get-Content '{name}' | Out-Printer -Name '{conf.get('printer', '')}'"]
        else:
            cmd = lp_command(Path(name), conf.get('printer', ''), 1, False, conf.get('paper', 'A4'),
                             conf.get('print_color', True))
        try:
            r = run(cmd, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            return {'ok': False, 'output': '', 'error': explain(exc, conf.get('printer', ''), platform)}
        out = (r.stdout or r.stderr or '').strip()[-300:]
        error = ''
        if r.returncode != 0:
            error = _service_down(run, platform) or explain(out or f'exit code {r.returncode}',
                                                            conf.get('printer', ''), platform)
        return {'ok': r.returncode == 0, 'output': out, 'error': error}
    finally:
        Path(name).unlink(missing_ok=True)


class Devices:
    """Paired desktop apps that can print: they announce themselves while running (heartbeat)."""

    def __init__(self):
        self.seen: dict[str, dict] = {}

    def announce(self, device_id: str, name: str = '', printers: list[str] | None = None):
        self.seen[device_id] = {'id': device_id, 'name': name, 'printers': list(printers or []), 'ts': time.time()}

    def online(self, now: float | None = None) -> list[dict]:
        now = now or time.time()
        return [d for d in self.seen.values() if now - d['ts'] <= ONLINE_SECONDS]
