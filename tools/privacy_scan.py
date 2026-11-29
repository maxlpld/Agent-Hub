#!/usr/bin/env python3
"""Privacy scan: no home paths, IP addresses, tokens, e-mail addresses, tailnet names or private-beta names in
the repository or the built packages.

    python tools/privacy_scan.py                 # tracked files of this repository
    python tools/privacy_scan.py dist/*.whl      # also the contents of built wheels / archives
    python tools/privacy_scan.py --history       # every version of every file in the git history

Exit code 1 and one line per finding when something is found. Run by local-ci before every push.
"""
from __future__ import annotations

import ipaddress
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_FILES = {'tools/privacy_scan.py', 'tests/test_privacy.py'}
BINARY = {'.png', '.ico', '.icns', '.otf', '.ttf', '.woff', '.woff2', '.whl', '.zip', '.gz', '.pyc', '.jpg'}

PATTERNS = {
    'home path': re.compile(r'(?:/home/|/Users/|[A-Za-z]:\\Users\\)(?!agenthub\b|runner\b|you\b|user\b|<)'
                            r'[A-Za-z0-9._-]+'),
    'e-mail address': re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}'),
    'token or key': re.compile(r'sk-(?=[A-Za-z0-9_-]*\d)(?:ant-|or-v1-|proj-)?[A-Za-z0-9_-]{24,}|AIza[0-9A-Za-z_-]{30,}|'
                               r'gh[pousr]_[A-Za-z0-9]{30,}|xox[bpa]-[A-Za-z0-9-]{20,}|AKIA[0-9A-Z]{16}|'
                               r'-----BEGIN [A-Z ]*PRIVATE KEY'),
    'tailnet name': re.compile(r'\b(?!myserver\b|server\b)[a-z0-9-]+\.(?!tail1234\b|tailnet\b|<)[a-z0-9-]+\.ts\.net\b'),
    'private beta part': re.compile(r'(?i)nano[ _-]?companion|supervisor mode|mad supervisors|beta[ _-]worker|'
                                    r'admin[ _-]console|beta[ _-]keys?\b|spm-signing|extension_signing_key'),
}
ALLOWED_EMAIL_DOMAINS = ('example.org', 'example.com', 'example.net', 'users.noreply.github.com', 'x.org', 'b.org',
                         'y.org', 'x.com', 'test')
IPV4 = re.compile(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])')


def ip_problem(text: str) -> list[str]:
    out = []
    for m in IPV4.finditer(text):
        try:
            ip = ipaddress.ip_address(m.group(0))
        except ValueError:
            continue
        if ip.is_loopback or ip.is_unspecified or str(ip).startswith(('192.0.2.', '198.51.100.', '203.0.113.')):
            continue
        out.append(m.group(0))
    return out


def scan_text(name: str, text: str) -> list[str]:
    findings = []
    for label, pattern in PATTERNS.items():
        for m in pattern.finditer(text):
            value = m.group(0)
            if label == 'e-mail address' and value.lower().endswith(ALLOWED_EMAIL_DOMAINS):
                continue
            if label == 'e-mail address' and re.search(r'@\d', value):        # version pins like pkg@1.2.3
                continue
            findings.append(f'{name}: {label}: {value[:60]}')
    findings += [f'{name}: IP address: {ip}' for ip in ip_problem(text)]
    return findings


def tracked_files() -> list[Path]:
    out = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
                         capture_output=True, text=True).stdout
    return [ROOT / f for f in out.split('\0') if f]


def scan_repo() -> list[str]:
    findings = []
    for p in tracked_files():
        rel = p.relative_to(ROOT).as_posix()
        if rel in SKIP_FILES or p.suffix.lower() in BINARY or not p.is_file():
            continue
        try:
            findings += scan_text(rel, p.read_text(encoding='utf8'))
        except UnicodeDecodeError:
            continue
    return findings


def scan_archive(path: Path) -> list[str]:
    findings = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            name = info.filename
            if Path(name).suffix.lower() in BINARY or name.endswith('/'):
                continue
            if any(name.endswith(s) for s in SKIP_FILES):
                continue
            try:
                text = z.read(info).decode('utf8')
            except UnicodeDecodeError:
                continue
            findings += scan_text(f'{path.name}!{name}', text)
    return findings


def scan_history() -> list[str]:
    """Every blob ever committed (all branches and tags), once each."""
    findings = []
    revs = subprocess.run(['git', '-C', str(ROOT), 'rev-list', '--all', '--objects'], capture_output=True,
                          text=True).stdout.splitlines()
    seen = set()
    for line in revs:
        sha, _, name = line.partition(' ')
        if not name or sha in seen or name in SKIP_FILES or Path(name).suffix.lower() in BINARY:
            continue
        seen.add(sha)
        kind = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-t', sha], capture_output=True, text=True).stdout.strip()
        if kind != 'blob':
            continue
        data = subprocess.run(['git', '-C', str(ROOT), 'cat-file', 'blob', sha], capture_output=True).stdout
        try:
            findings += scan_text(f'{name}@{sha[:8]}', data.decode('utf8'))
        except UnicodeDecodeError:
            continue
    log = subprocess.run(['git', '-C', str(ROOT), 'log', '--all', '--format=%H %an <%ae> %cn <%ce>%n%B'],
                         capture_output=True, text=True).stdout
    findings += [f for f in scan_text('commit messages', log)]
    return findings


def main(argv) -> int:
    findings = scan_history() if '--history' in argv else scan_repo()
    for arg in argv:
        if arg.endswith(('.whl', '.zip')):
            findings += scan_archive(Path(arg))
    for f in findings:
        print(f)
    print(f'privacy scan: {len(findings)} finding(s)')
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
