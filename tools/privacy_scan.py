#!/usr/bin/env python3
"""Privacy scan: no home paths, IP addresses, tokens, e-mail addresses, tailnet names or private-beta names in
the repository or the built packages.

    python tools/privacy_scan.py                 # tracked files of this repository
    python tools/privacy_scan.py dist/*.whl      # also the contents of built wheels / archives
    python tools/privacy_scan.py --history       # every version of every file in the git history

Your own private values are searched too, on your computer only: every value of Agent Hub's "Your details" and
"Project values" (``library/*.private.json`` in the data folder), and the words listed one per line in
``~/.config/agent-hub/privacy-words.txt`` (or the file named by ``AGENT_HUB_PRIVACY_WORDS``). They are never printed:
a finding names the value's key only.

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
ALLOWED_EMAILS = ('noreply@github.com',)   # GitHub's own committer of merges made on github.com (no person)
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


def _data_roots() -> list[Path]:
    import os
    home = Path.home()
    roots = [home / '.local' / 'share', home / 'Library' / 'Application Support', home / '.config']
    if os.environ.get('APPDATA'):
        roots.append(Path(os.environ['APPDATA']))
    if os.environ.get('AGENT_HUB_DATA'):
        roots.append(Path(os.environ['AGENT_HUB_DATA']))
    return [r for r in roots if r.is_dir()]


def personal_words() -> dict[str, str]:
    """``{value: label}`` of the user's private values on this computer (never part of the repository)."""
    import json
    import os
    words = {}
    for root in _data_roots():
        found = []
        for pattern in ('library/*.private.json', '*/library/*.private.json', '*/*/library/*.private.json',
                        'library/*/profile.private.json', '*/library/*/profile.private.json',
                        '*/*/library/*/profile.private.json'):
            try:
                found += list(root.glob(pattern))
            except OSError:
                continue
        for f in found:
            try:
                data = json.loads(f.read_text(encoding='utf8'))
            except (OSError, ValueError):
                continue
            for key, value in (data.items() if isinstance(data, dict) else []):
                v = value.strip() if isinstance(value, str) else ''
                digits = sum(ch.isdigit() for ch in v)
                if len(v) >= 5 and (digits >= 5 or digits < len(v) / 2):   # no short numbers like "20.00"
                    words[v] = f'private value {key}'
    listed = Path(os.environ.get('AGENT_HUB_PRIVACY_WORDS') or Path.home() / '.config' / 'agent-hub' / 'privacy-words.txt')
    if listed.is_file():
        for i, line in enumerate(listed.read_text(encoding='utf8').splitlines(), 1):
            if len(line.strip()) >= 3 and not line.lstrip().startswith('#'):
                words[line.strip()] = f'listed private word (line {i})'
    return words


_PERSONAL = None
_VENDOR = None


def vendored(name: str, data: bytes) -> bool:
    """Third-party code kept exactly as published (web/src/vendor/SHA256SUMS lists each file): skipped, since its
    minified tables look like addresses and paths to the patterns above. A changed file is scanned as any other."""
    global _VENDOR
    if '/vendor/' not in '/' + name.replace('\\', '/'):
        return False
    if _VENDOR is None:
        sums = ROOT / 'src' / 'agent_hub' / 'web' / 'src' / 'vendor' / 'SHA256SUMS'
        _VENDOR = {line.split()[0] for line in sums.read_text(encoding='utf8').splitlines() if line.strip()} \
            if sums.is_file() else set()
    import hashlib
    return hashlib.sha256(data).hexdigest() in _VENDOR


def scan_text(name: str, text: str) -> list[str]:
    global _PERSONAL
    if _PERSONAL is None:
        _PERSONAL = personal_words()
    findings = []
    low = text.lower()
    for value, label in _PERSONAL.items():
        v = value.lower()
        if v in low and re.search(r'(?<![\w])' + re.escape(v) + r'(?![\w])', low):
            findings.append(f'{name}: {label}')
    for label, pattern in PATTERNS.items():
        for m in pattern.finditer(text):
            value = m.group(0)
            if label == 'e-mail address' and (value.lower().endswith(ALLOWED_EMAIL_DOMAINS) or
                                              value.lower() in ALLOWED_EMAILS):
                continue
            if label == 'e-mail address' and re.search(r'@\d', value):        # version pins like pkg@1.2.3
                continue
            # 0.23.2: the licence of a font that comes with Mona names its foundry's public contact; the text is kept
            # as published (only e-mail addresses are let through there: names and everything else are still checked)
            if label == 'e-mail address' and re.search(r'resources/fonts/[a-z0-9-]+/LICENSE\.txt$', name):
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
        if vendored(rel, p.read_bytes()):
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
            raw = z.read(info)
            if vendored(name, raw):
                continue
            try:
                text = raw.decode('utf8')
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
        if vendored(name, data):
            continue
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
