"""0.7 glossary: one word per concept (docs/GLOSSARY.md). A banned synonym in a user-visible string of the app, the
web interface or a user guide fails this test."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from agent_hub import glossary

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src' / 'agent_hub'
USER_DOCS = ['README.md', 'docs/FEATURES.md', 'docs/SERVER_MODE.md', 'docs/PROVIDERS.md', 'docs/INSTALL.md',
             'docs/EMAIL_CALENDAR_OAUTH.md', 'docs/GLOSSARY.md']
SKIP_FILES = {'glossary.py'}


def _python_strings(path: Path):
    tree = ast.parse(path.read_text(encoding='utf8'))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            if ' ' in node.value.strip():                         # text, not a key or an identifier
                yield node.lineno, node.value


def _js_strings(path: Path):
    for i, line in enumerate(path.read_text(encoding='utf8').splitlines(), 1):
        if line.lstrip().startswith('//'):
            continue
        for m in re.finditer(r"'((?:[^'\\]|\\.)*)'|`((?:[^`\\]|\\.)*)`|\"((?:[^\"\\]|\\.)*)\"", line):
            text = next(g for g in m.groups() if g is not None)
            if ' ' in text.strip():
                yield i, text


def test_glossary_terms_are_documented():
    text = (ROOT / 'docs' / 'GLOSSARY.md').read_text(encoding='utf8').lower()
    for term in glossary.TERMS:
        assert f'**{term}**' in text, term
    assert glossary.problems('Test connection') == [] and glossary.problems('OAuth client id') == []
    assert glossary.problems('Add a connection') and glossary.problems('the hub engine')
    assert glossary.problems('This allows you to seamlessly sync', writing=True)


def test_no_banned_synonym_in_the_app():
    found = []
    for path in sorted(SRC.rglob('*.py')):
        if path.name in SKIP_FILES or 'dist' in path.parts:
            continue
        for line, text in _python_strings(path):
            for problem in glossary.problems(text):
                found.append(f'{path.relative_to(ROOT)}:{line}: {problem} in {text[:80]!r}')
    assert not found, '\n'.join(found)


def test_no_banned_synonym_in_the_web_interface():
    found = []
    for path in sorted((SRC / 'web' / 'src' / 'js').glob('*.js')):
        if path.name == 'icons.js':
            continue
        for line, text in _js_strings(path):
            for problem in glossary.problems(text):
                found.append(f'{path.relative_to(ROOT)}:{line}: {problem} in {text[:80]!r}')
    guide = json.loads((SRC / 'web' / 'src' / 'guide' / 'server-guide.json').read_text(encoding='utf8'))

    def walk(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for v in value.values():
                yield from walk(v)
        elif isinstance(value, list):
            for v in value:
                yield from walk(v)
    for text in walk(guide):
        if text.startswith(('curl ', 'sudo ', 'docker ', 'tar ')):
            continue
        for problem in glossary.problems(re.sub(r'`[^`]*`', '', text)):
            found.append(f'server-guide.json: {problem} in {text[:80]!r}')
    assert not found, '\n'.join(found)


def test_no_banned_synonym_in_the_user_guides():
    found = []
    for name in USER_DOCS:
        text = (ROOT / name).read_text(encoding='utf8')
        if name.endswith('GLOSSARY.md'):                 # it lists the banned words on purpose
            text = text.split('## Words that are fine')[0]
            text = '\n'.join(line for line in text.splitlines() if not line.startswith('|'))
        text = re.sub(r'```.*?```', '', text, flags=re.S)
        text = re.sub(r'`[^`]*`', '', text)
        text = re.sub(r'\]\([^)]*\)', ']', text)          # link targets
        for i, line in enumerate(text.splitlines(), 1):
            for problem in glossary.problems(line):
                found.append(f'{name}:{i}: {problem} in {line.strip()[:90]!r}')
    assert not found, '\n'.join(found)
