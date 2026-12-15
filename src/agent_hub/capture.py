"""0.23 — photos of paper, read by a model, never kept (Qt-free).

From the phone (or any device) a photo of handwritten notes, of a handwritten to-do list or of a sketch is sent to
the engine. A model the user chooses — a subscription agent (Claude Code, Codex, Pi) or an API account that reads
pictures — turns it into:

* ``notes``: the notes as Markdown (headings, lists, formulas kept), with every drawing on the page redrawn as a
  clean SVG and put in its place;
* ``todo``: the tasks, with what the page says of their dates, subtasks and ticks;
* ``sketch``: the drawing redrawn as a clean vector picture — straight lines straight, circles round, arrows,
  labels as text.

**The photo is not kept.** It is made smaller in memory (at most 2000 px, JPEG), written to a private temporary
folder (``<data>/tmp/capture/<job>/``) only for the time the model reads it, and that folder is deleted as soon as
the job ends — answered, failed or cancelled. What a subscription agent writes of the session on this computer
(Claude Code under ``~/.claude/projects``, Codex under ``~/.codex/sessions``, where the picture may be copied) is
deleted with it. Leftovers of a crash are deleted when the engine starts. Only the text, the tasks and the clean
drawing come back.

``trace`` redraws a sketch with no model at all, on this computer: the ink is separated from the paper, its outlines
followed and smoothed into an SVG (the fallback when no model can read pictures, or when the user asks for it).
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

MAX_PHOTO = 25_000_000
MAX_SIDE = 2000
KINDS = ('notes', 'todo', 'sketch')
INK = '#1A1D22'
TIMEOUT = 600
VISION_WIRES = ('openai', 'anthropic', 'gemini', 'ollama')

SVG_RULES = (
    'Redraw it as ONE clean SVG: <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 W H"> with W and H in the '
    'proportions of the drawing. Make it a neat technical drawing of what was meant, not a copy of the strokes: '
    'straight lines straight, right angles square, circles and ellipses as <circle>/<ellipse>, boxes as <rect>, '
    'arrows as lines with a small filled triangle at the tip, curves as smooth <path>s, axes and plots with their '
    'ticks, repeated shapes identical and evenly spaced. Every handwritten word, number or formula of the drawing '
    'becomes <text> (font-family="Inter, Arial, sans-serif"), at its place. Black ink #1A1D22, stroke-width about '
    '2.5 (relative to the viewBox), fill="none" unless the paper shows a filled or shaded area; keep the colours '
    'of coloured ink. No <script>, no <image>, no external links, no CSS classes.')

PROMPTS = {
    'notes': (
        'The picture is a photo of handwritten notes (it may be tilted, shadowed or on squared paper). Read it and '
        'write the notes out faithfully.\n\n'
        'Answer in exactly this form, with nothing before or after:\n'
        '<title>a short title for the notes</title>\n'
        '<markdown>\nthe notes as Markdown\n</markdown>\n'
        'then, only if the page has drawings (a sketch, a diagram, a plot, a schematic), one <svg>…</svg> per drawing.\n\n'
        'Markdown: keep the structure of the page (headings, lists and sub-lists, numbered items, indentation, '
        'boxed or underlined words as **bold**), formulas as $…$, chemical formulas as \\ce{…}, arrows as →. '
        'Write exactly what is written, in its language; correct nothing, add nothing, summarise nothing. An '
        'unreadable word is [?]. A crossed-out word is left out. Where drawing number N stood, write a line with '
        '[[drawing N]] alone.\n\nFor each drawing: ' + SVG_RULES),
    'todo': (
        'The picture is a photo of a handwritten to-do list (it may be tilted or shadowed). Read every task.\n\n'
        'Answer with one JSON object only, no code fence:\n'
        '{"list": "the list\'s heading, or empty", "tasks": [{"title": "…", "done": false, "due": "", '
        '"priority": 0, "notes": "", "subtasks": ["…"]}]}\n\n'
        'One entry per task, in the order of the page; an indented or bulleted line under a task is one of its '
        'subtasks. "done": true when the task is ticked or crossed out. "due": a date or time written next to the '
        'task, as YYYY-MM-DD or YYYY-MM-DDTHH:MM (today is {today}; a weekday means the next one), else "". '
        '"priority": 3 for !!!, "urgent" or a star, 2 for !!, 1 for !, else 0. Write each task exactly as written, '
        'in its language; an unreadable word is [?]. Nothing that is not on the page.'),
    'sketch': (
        'The picture is a photo of a sketch drawn by hand on paper (it may be tilted, shadowed, on squared paper). '
        'Ignore the paper, its lines or squares, shadows and the background. ' + SVG_RULES +
        '\n\nAnswer with the <svg>…</svg> only, then on its own last line <title>a short name for the drawing</title>.'),
}


class CaptureError(ValueError):
    pass


# ============================================================================ the photo, in memory
def prepare(data: bytes) -> tuple[bytes, str, tuple[int, int]]:
    """The photo upright (its camera orientation applied), at most ``MAX_SIDE`` px, as JPEG. Never written to disk
    here. Raises ``CaptureError`` for something that is not a picture."""
    if not data:
        raise CaptureError('No photo was received')
    if len(data) > MAX_PHOTO:
        raise CaptureError('This photo is too large (more than 25 MB)')
    try:
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(data)) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ('RGBA', 'LA', 'P'):
                back = Image.new('RGB', im.size, 'white')
                im = im.convert('RGBA')
                back.paste(im, mask=im.split()[-1])
                im = back
            im = im.convert('RGB')
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            im.save(out, 'JPEG', quality=88)
            return out.getvalue(), 'image/jpeg', im.size
    except CaptureError:
        raise
    except Exception as exc:
        raise CaptureError('This is not a photo Mona can read (JPEG, PNG, HEIC is not supported: take it as JPEG)') from exc


# ============================================================================ which models read pictures
def can_read_pictures(backend: dict) -> bool:
    kind = backend.get('kind')
    if kind in ('claude-code', 'codex', 'pi'):
        return True
    if kind == 'api':
        return (backend.get('wire') or '') in VISION_WIRES
    return kind == 'ollama'              # a local model reads pictures only if it is a vision model: it says so


def choose(backends: list[dict], wanted: str) -> dict:
    if wanted and wanted != 'auto':
        found = next((b for b in backends if b.get('key') == wanted), None)
        if found is None:
            raise CaptureError('This model is not available now: choose another one')
        if not can_read_pictures(found):
            raise CaptureError(f'{found.get("label", wanted)} cannot read pictures: choose another model')
        return found
    order = ('claude-code', 'codex', 'api', 'pi', 'ollama')
    ready = [b for b in backends if can_read_pictures(b)]
    ready.sort(key=lambda b: order.index(b.get('kind')) if b.get('kind') in order else 9)
    if not ready:
        raise CaptureError('No model that reads pictures is connected: add Claude, ChatGPT or an API account '
                           '(Settings › AI accounts), or redraw the sketch on this computer')
    return ready[0]


# ============================================================================ asking the model
def _subscription_prompt(kind: str, name: str) -> str:
    return (f'Open the picture {name} in the current folder with your Read tool and look at it. Do not change, '
            'create or delete any file and run no command.\n\n' + PROMPTS[kind])


def _forget_agent_session(kind: str, folder: Path, started: float):
    """Delete what a subscription agent wrote of this session on this computer (it may hold the picture)."""
    home = Path.home()
    try:
        if kind == 'claude-code':
            name = re.sub(r'[^A-Za-z0-9]', '-', str(folder.resolve()))
            bases = [home / '.claude' / 'projects']
            if os.environ.get('CLAUDE_CONFIG_DIR'):
                bases.append(Path(os.environ['CLAUDE_CONFIG_DIR']) / 'projects')
            for base in bases:
                target = base / name
                if target.is_dir():
                    shutil.rmtree(target, ignore_errors=True)
        elif kind in ('codex', 'pi'):
            roots = [home / '.codex' / 'sessions'] if kind == 'codex' else [home / '.pi' / 'agent' / 'sessions']
            marker = str(folder.resolve()).encode()
            for root in roots:
                if not root.is_dir():
                    continue
                for path in root.rglob('*.jsonl'):
                    try:
                        if path.stat().st_mtime < started - 5:
                            continue
                        with open(path, 'rb') as f:
                            head = f.read(65536)
                        if marker in head or marker.replace(b'/', b'\\\\') in head:
                            path.unlink(missing_ok=True)
                    except OSError:
                        continue
                for sub in root.iterdir():          # a folder of its own per session (Pi): removed when empty
                    if sub.is_dir() and marker.replace(b'/', b'-').decode('utf8', 'replace').strip('-') in sub.name:
                        shutil.rmtree(sub, ignore_errors=True)
    except OSError:
        pass


def ask_subscription(backend: dict, kind: str, folder: Path, name: str, run=subprocess.run,
                     prompt: str = '') -> tuple[str, str]:
    """A subscription agent in print mode, in the photo's own temporary folder: ``(text, model)``."""
    exe = backend.get('executable') or backend.get('key')
    text = prompt or _subscription_prompt(kind, name).replace('{today}', time.strftime('%Y-%m-%d (%A)'))
    env = dict(os.environ, **(backend.get('env') or {}))
    started = time.time()
    try:
        if backend.get('kind') == 'codex':
            args = [exe, 'exec', '--skip-git-repo-check', '--sandbox', 'read-only', '-i', name, '-']
            r = run(args, input=prompt or prompt_for(kind), capture_output=True, text=True, encoding='utf-8', errors='replace',     # the picture: -i
                    timeout=TIMEOUT, cwd=str(folder), env=env)
            out = r.stdout
        elif backend.get('kind') == 'pi':
            args = [exe, '-p', '@' + name, prompt or prompt_for(kind)]              # the picture: @file
            r = run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=TIMEOUT, cwd=str(folder), env=env)
            out = r.stdout
        else:
            args = [exe, '-p', '--output-format', 'json', '--allowedTools', 'Read']
            r = run(args, input=text, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=TIMEOUT, cwd=str(folder), env=env)
            out = r.stdout
            try:
                data = json.loads(r.stdout)
                out = data.get('result') or ''
                if data.get('is_error'):
                    raise RuntimeError(out or 'the agent stopped')
            except (ValueError, AttributeError):
                pass
        if r.returncode != 0 and not out.strip():
            raise RuntimeError((r.stderr or '').strip()[-400:] or f'{backend.get("label")} stopped')
        return out, backend.get('model', '') or backend.get('label', '')
    finally:
        _forget_agent_session(backend.get('kind', ''), folder, started)


def ask_api(backend: dict, kind: str, photo: bytes, mime: str) -> tuple[str, str]:
    """An API account or a local model, with the picture in the request (nothing on disk)."""
    from . import settings_store as ss
    from .agents.providers import request_chat_full
    from .agents.security import CredentialStore
    conn = backend.get('connection') or {'provider': backend.get('provider', ''), 'id': ''}
    if backend.get('kind') == 'ollama' or backend.get('wire') == 'ollama':
        provider, key, base = 'ollama', 'local', backend.get('base') or 'http://127.0.0.1:11434'
    else:
        key = ss.api_key(conn) if conn.get('id') else CredentialStore().get(backend.get('provider', ''))
        wire = backend.get('wire') or 'openai'
        provider = wire if wire in ('anthropic', 'gemini') else (
            backend['provider'] if backend.get('provider') in ('openai', 'openrouter') else 'custom')
        base = backend.get('base') or ss.PROVIDERS.get(backend.get('provider', ''), {}).get('base', '')
    result = request_chat_full(provider, backend['model'], [{'role': 'user', 'content': prompt_for(kind)}],
                               key or 'local', base, timeout=TIMEOUT, max_tokens=8000, image=(photo, mime))
    return result['text'], result.get('model', backend.get('model', ''))


def prompt_for(kind: str) -> str:
    return PROMPTS[kind].replace('{today}', time.strftime('%Y-%m-%d (%A)'))


# ============================================================================ reading the answers
def clean_svg(text: str) -> str:
    """An SVG a model wrote, made safe (assets.sanitise_svg) and checked to be a drawing; '' when it is not."""
    from xml.etree import ElementTree as ET
    from .documents.assets import sanitise_svg, AssetError
    m = re.search(r'<svg\b.*?</svg\s*>', text or '', flags=re.S | re.I)
    if not m:
        return ''
    svg = m.group(0)
    if 'xmlns=' not in svg[:400]:
        svg = svg.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    try:
        svg = sanitise_svg(svg.encode('utf8')).decode('utf8')
        root = ET.fromstring(svg)
    except (AssetError, ET.ParseError, ValueError):
        return ''
    drawn = [e for e in root.iter() if e.tag.split('}')[-1] in ('path', 'line', 'polyline', 'polygon', 'rect',
                                                                 'circle', 'ellipse', 'text')]
    if not drawn:
        return ''
    if not root.get('viewBox'):
        w, h = root.get('width', '800'), root.get('height', '600')
        try:
            root.set('viewBox', f'0 0 {float(re.sub("[a-z%]", "", w))} {float(re.sub("[a-z%]", "", h))}')
            svg = ET.tostring(root, encoding='unicode')
        except ValueError:
            pass
    return svg.strip() + '\n'


def parse(kind: str, text: str) -> dict:
    text = str(text or '').strip()
    if kind == 'todo':
        body = re.sub(r'^```[a-z]*\s*|\s*```$', '', text, flags=re.I)
        m = re.search(r'\{.*\}', body, flags=re.S)
        try:
            data = json.loads(m.group(0) if m else body)
        except ValueError as exc:
            raise CaptureError('The model did not answer with a list of tasks: try again, or another model') from exc
        tasks = []
        for t in data.get('tasks') or []:
            if not isinstance(t, dict) or not str(t.get('title', '')).strip():
                continue
            due = str(t.get('due') or '').strip()
            if due and not re.fullmatch(r'\d{4}-\d{2}-\d{2}(T\d{2}:\d{2})?', due):
                due = ''
            try:
                priority = max(0, min(3, int(t.get('priority') or 0)))
            except (TypeError, ValueError):
                priority = 0
            tasks.append({'title': str(t['title']).strip()[:500], 'done': bool(t.get('done')), 'due': due,
                          'priority': priority, 'notes': str(t.get('notes') or '')[:2000],
                          'subtasks': [str(s).strip()[:300] for s in t.get('subtasks') or [] if str(s).strip()][:50]})
        if not tasks:
            raise CaptureError('No task could be read on this photo')
        return {'list': str(data.get('list') or '').strip()[:80], 'tasks': tasks}
    if kind == 'sketch':
        svg = clean_svg(text)
        if not svg:
            raise CaptureError('The model did not redraw the sketch')
        title = re.search(r'<title>(.*?)</title>\s*$', text, flags=re.S)
        return {'svg': svg, 'title': (title.group(1).strip()[:80] if title else '') or 'Sketch'}
    # notes
    title = re.search(r'<title>(.*?)</title>', text, flags=re.S)
    body = re.search(r'<markdown>\s*(.*?)\s*</markdown>', text, flags=re.S)
    markdown = body.group(1) if body else re.sub(r'<svg\b.*?</svg\s*>|<title>.*?</title>', '', text, flags=re.S | re.I)
    rest = text[body.end():] if body else text
    drawings = [clean_svg(m.group(0)) for m in re.finditer(r'<svg\b.*?</svg\s*>', rest, flags=re.S | re.I)]
    drawings = [d for d in drawings if d]
    markdown = re.sub(r'^```(?:markdown|md)?\s*|\s*```$', '', markdown.strip(), flags=re.I).strip()
    if not markdown and not drawings:
        raise CaptureError('No text could be read on this photo')
    return {'title': (title.group(1).strip()[:80] if title else ''), 'markdown': markdown, 'drawings': drawings}


# ============================================================================ redrawing a sketch with no model
def trace(photo: bytes, max_side: int = 900) -> str:
    """The ink of a sketch as a clean, smooth vector drawing (SVG), computed here: paper, squares and shadows are
    removed, every stroke's outline is followed and smoothed. Pure Python and Pillow."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps
    with Image.open(io.BytesIO(photo)) as im:
        im = ImageOps.exif_transpose(im).convert('L')
        im.thumbnail((max_side, max_side))
    # the paper's light: a wide blur; ink = what is clearly darker than the paper around it
    background = im.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.GaussianBlur(12))
    darker = ImageChops.subtract(background, im)
    hist = darker.histogram()
    level = _otsu(hist)
    level = max(level, 28)                          # light lines of squared paper and noise stay paper
    ink = darker.point(lambda v: 255 if v > level else 0).convert('1')
    ink = ink.convert('L').filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))   # specks away
    ink = ink.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))                # small gaps closed
    w, h = ink.size
    px = ink.load()
    mask = [[px[x, y] > 127 for x in range(w)] for y in range(h)]
    loops = _outlines(mask, w, h)
    paths = []
    for loop in loops:
        if abs(_area(loop)) < 6:
            continue
        pts = _simplify(loop, 0.9)
        if len(pts) >= 3:
            paths.append(_smooth(pts))
    if not paths:
        raise CaptureError('No drawing was found on this photo')
    # crop to the drawing, with a margin
    xs = [p[0] for loop in loops for p in loop]
    ys = [p[1] for loop in loops for p in loop]
    x0, y0 = max(0, min(xs) - 8), max(0, min(ys) - 8)
    x1, y1 = min(w, max(xs) + 8), min(h, max(ys) + 8)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {y0} {x1 - x0} {y1 - y0}" '
            f'width="{x1 - x0}" height="{y1 - y0}"><path fill="{INK}" fill-rule="evenodd" d="'
            + ' '.join(paths) + '"/></svg>\n')


def _otsu(hist: list[int]) -> int:
    total = sum(hist)
    if not total:
        return 128
    sum_all = sum(i * c for i, c in enumerate(hist))
    best, level, weight, acc = 0.0, 0, 0, 0
    for i, c in enumerate(hist):
        weight += c
        if not weight or weight == total:
            continue
        acc += i * c
        m0 = acc / weight
        m1 = (sum_all - acc) / (total - weight)
        between = weight * (total - weight) * (m0 - m1) ** 2
        if between > best:
            best, level = between, i
    return level


def _outlines(mask, w, h) -> list[list[tuple[int, int]]]:
    """The closed outlines between ink and paper, along pixel edges, ink on the right of each edge."""
    edges: dict[tuple[int, int], list[tuple[int, int]]] = {}

    def ink(x, y):
        return 0 <= x < w and 0 <= y < h and mask[y][x]

    for y in range(h):
        row = mask[y]
        for x in range(w):
            if not row[x]:
                continue
            if not ink(x, y - 1):
                edges.setdefault((x, y), []).append((x + 1, y))
            if not ink(x + 1, y):
                edges.setdefault((x + 1, y), []).append((x + 1, y + 1))
            if not ink(x, y + 1):
                edges.setdefault((x + 1, y + 1), []).append((x, y + 1))
            if not ink(x - 1, y):
                edges.setdefault((x, y + 1), []).append((x, y))
    loops = []
    while edges:
        start, ends = next(iter(edges.items()))
        loop = [start]
        here = start
        prev = None
        while True:
            outs = edges.get(here)
            if not outs:
                break
            if len(outs) > 1 and prev is not None:
                # at a corner touched by two strokes: turn right (keeps each stroke's own outline)
                dx, dy = here[0] - prev[0], here[1] - prev[1]
                right = (here[0] - dy, here[1] + dx)
                nxt = right if right in outs else outs[0]
            else:
                nxt = outs[0]
            outs.remove(nxt)
            if not outs:
                del edges[here]
            prev, here = here, nxt
            if here == start:
                break
            loop.append(here)
        if len(loop) > 2:
            loops.append(loop)
    return loops


def _area(pts) -> float:
    return sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts))) / 2


def _simplify(pts, eps: float):
    """Douglas–Peucker on a closed outline (the staircase of pixels becomes straight and curved lines)."""
    if len(pts) < 4:
        return pts
    far = max(range(len(pts)), key=lambda i: (pts[i][0] - pts[0][0]) ** 2 + (pts[i][1] - pts[0][1]) ** 2)

    def dp(seq):
        if len(seq) < 3:
            return seq
        (ax, ay), (bx, by) = seq[0], seq[-1]
        dx, dy = bx - ax, by - ay
        norm = (dx * dx + dy * dy) ** 0.5 or 1.0
        best, idx = 0.0, 0
        for i in range(1, len(seq) - 1):
            d = abs(dy * seq[i][0] - dx * seq[i][1] + bx * ay - by * ax) / norm
            if d > best:
                best, idx = d, i
        if best <= eps:
            return [seq[0], seq[-1]]
        return dp(seq[:idx + 1])[:-1] + dp(seq[idx:])
    import sys
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 20000))
    first = dp(pts[:far + 1])
    second = dp(pts[far:] + [pts[0]])
    return first[:-1] + second[:-1]


def _smooth(pts) -> str:
    """A closed outline as quadratic curves through the middles of its sides (no corner of a pixel stays)."""
    def f(v):
        return f'{v:.1f}'.rstrip('0').rstrip('.')
    n = len(pts)
    mids = [((pts[i][0] + pts[(i + 1) % n][0]) / 2, (pts[i][1] + pts[(i + 1) % n][1]) / 2) for i in range(n)]
    d = f'M{f(mids[-1][0])} {f(mids[-1][1])}'
    for i in range(n):
        d += f'Q{f(pts[i][0])} {f(pts[i][1])} {f(mids[i][0])} {f(mids[i][1])}'
    return d + 'Z'


# ============================================================================ the jobs
class Captures:
    """Jobs that read a photo. Thread-safe; the photo of a job lives only while the job runs."""

    def __init__(self, data_root: Path, backends):
        self.root = Path(data_root) / 'tmp' / 'capture'
        self.backends = backends                         # callable → the engine's current list of models
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()
        shutil.rmtree(self.root, ignore_errors=True)    # leftovers of a crash: never kept
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass
        self.ask_subscription = ask_subscription
        self.ask_api = ask_api

    def start(self, kind: str, data: bytes, backend: str = 'auto', local: bool = False) -> dict:
        if kind not in KINDS:
            raise CaptureError('Unknown kind of photo')
        photo, mime, size = prepare(data)
        del data
        chosen = None if local else choose(list(self.backends() or []), backend)
        if local and kind != 'sketch':
            raise CaptureError('Only a sketch can be redrawn without a model')
        job = {'id': uuid.uuid4().hex[:12], 'kind': kind, 'state': 'running', 'started': time.time(),
               'backend': chosen.get('key') if chosen else 'local', 'label': chosen.get('label') if chosen else
               'This computer', 'result': None, 'error': '', 'model': '', 'cancelled': False, 'photo_kept': True}
        with self.lock:
            for old in [k for k, j in self.jobs.items() if j['state'] != 'running' and time.time() - j['started'] > 900]:
                self.jobs.pop(old, None)                 # results nobody read are forgotten after 15 minutes
            self.jobs[job['id']] = job
        threading.Thread(target=self._work, args=(job, chosen, photo, mime), daemon=True,
                         name='capture-' + job['id']).start()
        return self.public(job)

    def _work(self, job: dict, backend: dict | None, photo: bytes, mime: str):
        folder = self.root / job['id']
        outcome: dict = {}
        try:
            if backend is None:
                svg = trace(photo)
                result = {'svg': svg, 'title': 'Sketch', 'traced': True}
            elif backend.get('kind') in ('claude-code', 'codex', 'pi'):
                folder.mkdir(parents=True)
                try:
                    os.chmod(folder, 0o700)
                except OSError:
                    pass
                (folder / 'photo.jpg').write_bytes(photo)
                text, job['model'] = self.ask_subscription(backend, job['kind'], folder, 'photo.jpg')
                result = parse(job['kind'], text)
            else:
                text, job['model'] = self.ask_api(backend, job['kind'], photo, mime)
                result = parse(job['kind'], text)
            if job['kind'] == 'sketch' and backend is not None and not result.get('svg'):
                result = {'svg': trace(photo), 'title': 'Sketch', 'traced': True}
            outcome = {'state': 'done', 'result': result}
        except CaptureError as exc:
            outcome = {'state': 'error', 'error': str(exc)}
        except subprocess.TimeoutExpired:
            outcome = {'state': 'error', 'error': 'The model took too long to read the photo'}
        except Exception as exc:                          # noqa: BLE001 — said to the user, never a crash
            outcome = {'state': 'error', 'error': str(exc)[:400] or exc.__class__.__name__}
        finally:
            shutil.rmtree(folder, ignore_errors=True)    # the photo is gone, whatever happened ...
            del photo
            job['photo_kept'] = folder.exists()
            if job.get('cancelled'):
                outcome = {'state': 'cancelled', 'result': None}
            job.update(outcome or {'state': 'error', 'error': 'stopped'})   # ... before the job says it is over

    def public(self, job: dict) -> dict:
        return {k: job[k] for k in ('id', 'kind', 'state', 'backend', 'label', 'result', 'error', 'model',
                                    'photo_kept')}

    def get(self, job_id: str) -> dict:
        with self.lock:
            job = self.jobs.get(job_id)
        if job is None:
            raise KeyError('no such capture')
        out = self.public(job)
        if job['state'] in ('done', 'error', 'cancelled'):
            with self.lock:
                self.jobs.pop(job_id, None)              # read once: nothing of it stays on the engine
        return out

    def cancel(self, job_id: str) -> dict:
        with self.lock:
            job = self.jobs.get(job_id)
        if job is None:
            raise KeyError('no such capture')
        job['cancelled'] = True
        if job['state'] != 'running':
            with self.lock:
                self.jobs.pop(job_id, None)
        return {'cancelled': job_id}


def svg_data_url(svg: str) -> str:
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode('utf8')).decode()
