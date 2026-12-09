"""Programs started from the Code page: a file run, a terminal command, a venv or pip job.

Output streams to the page as ``code.output`` events (batched), the end as ``code.job``. A job keeps the last
output so a page opened later (or Mona, asked to look at an error) can read it."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

from . import pyenv

KEEP = 400_000                 # characters of output kept per job
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

# How a file is run, by extension. "{file}" is the path relative to the folder, "{stem}" without extension.
RUNNERS = {
    '.js': ['node', '{file}'], '.mjs': ['node', '{file}'], '.cjs': ['node', '{file}'],
    '.ts': ['npx', '--no-install', 'tsx', '{file}'],
    '.sh': ['bash', '{file}'], '.bash': ['bash', '{file}'], '.zsh': ['zsh', '{file}'],
    '.ps1': ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', '{file}'],
    '.bat': ['cmd', '/c', '{file}'], '.cmd': ['cmd', '/c', '{file}'],
    '.rb': ['ruby', '{file}'], '.pl': ['perl', '{file}'], '.php': ['php', '{file}'], '.lua': ['lua', '{file}'],
    '.r': ['Rscript', '{file}'], '.jl': ['julia', '{file}'], '.go': ['go', 'run', '{file}'],
    '.java': ['java', '{file}'], '.swift': ['swift', '{file}'], '.kts': ['kotlin', '{file}'],
    '.dart': ['dart', 'run', '{file}'], '.ex': ['elixir', '{file}'], '.exs': ['elixir', '{file}'],
    '.scala': ['scala', '{file}'], '.hs': ['runghc', '{file}'], '.ml': ['ocaml', '{file}'],
}
COMPILED = {'.c': 'gcc', '.cpp': 'g++', '.cc': 'g++', '.cxx': 'g++', '.rs': 'rustc'}


def run_command(folder, rel: str, conf: dict | None = None) -> tuple[list[str] | str, str]:
    """``(command, title)`` to run the file ``rel``: a list (run directly) or a string (through the shell)."""
    p = Path(rel)
    ext = p.suffix.lower()
    if ext in ('.py', '.pyw'):
        py = pyenv.python_for(folder, conf)
        if not py:
            raise RuntimeError('No Python found: create a virtual environment, or choose a Python in Settings › Code.')
        return py + ['-u', rel], f'python {rel}'
    if ext == '.rs' and (Path(folder) / 'Cargo.toml').is_file():
        return ['cargo', 'run'], 'cargo run'
    if ext in COMPILED:
        compiler = COMPILED[ext]
        out = str(Path('.mona-build') / (p.stem + ('.exe' if os.name == 'nt' else '')))
        run = out if os.name == 'nt' else './' + out
        cmd = (f'{compiler} "{rel}" -o "{out}"' if compiler != 'rustc' else f'rustc "{rel}" -o "{out}"')
        mk = 'if not exist .mona-build mkdir .mona-build' if os.name == 'nt' else 'mkdir -p .mona-build'
        return f'{mk} && {cmd} && "{run}"', f'{compiler} {rel}'
    runner = RUNNERS.get(ext)
    if runner is None:
        raise ValueError(f'Mona does not know how to run {p.name}. Set a run command for this folder '
                         '(the arrow next to Run).')
    cmd = [w.replace('{file}', rel).replace('{stem}', p.stem) for w in runner]
    return cmd, ' '.join(cmd)


def shell_argv(command: str) -> list[str]:
    if os.name == 'nt':
        ps = shutil.which('powershell') or shutil.which('pwsh')
        return [ps, '-NoProfile', '-Command', command] if ps else ['cmd', '/c', command]
    sh = '/bin/bash' if Path('/bin/bash').exists() else '/bin/sh'
    return [sh, '-c', command]


class Job:
    def __init__(self, jobs: 'Jobs', folder: str, title: str, kind: str):
        self.jobs = jobs
        self.id = 'j' + uuid.uuid4().hex[:12]
        self.folder = folder
        self.title = title
        self.kind = kind                    # run | terminal | venv | pip
        self.state = 'starting'
        self.code = None
        self.started = time.time()
        self.ended = 0.0
        self.output: list[tuple[str, str]] = []
        self._size = 0
        self._pending: list[tuple[str, str]] = []
        self._lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.on_exit = None

    def snapshot(self, with_output: bool = False) -> dict:
        out = {'id': self.id, 'folder': self.folder, 'title': self.title, 'kind': self.kind, 'state': self.state,
               'code': self.code, 'started': round(self.started, 3), 'ended': round(self.ended, 3)}
        if with_output:
            with self._lock:
                out['output'] = [{'stream': s, 'text': t} for s, t in self.output]
        return out

    def text(self, limit: int = 12000) -> str:
        with self._lock:
            whole = ''.join(t for _, t in self.output)
        return whole[-limit:]

    def add(self, stream: str, text: str):
        if not text:
            return
        with self._lock:
            if self.output and self.output[-1][0] == stream:
                self.output[-1] = (stream, self.output[-1][1] + text)
            else:
                self.output.append((stream, text))
            self._size += len(text)
            while self._size > KEEP and self.output:
                s, t = self.output[0]
                cut = min(len(t), self._size - KEEP)
                self._size -= cut
                if cut >= len(t):
                    self.output.pop(0)
                else:
                    self.output[0] = (s, t[cut:])
            self._pending.append((stream, text))
        self.jobs.flush_soon(self)

    def take_pending(self) -> list[tuple[str, str]]:
        with self._lock:
            out, self._pending = self._pending, []
        merged: list[list[str]] = []
        for s, t in out:
            if merged and merged[-1][0] == s:
                merged[-1][1] += t
            else:
                merged.append([s, t])
        return [(s, t) for s, t in merged]


class Jobs:
    def __init__(self, publish):
        self.publish = publish              # publish(event_type, **payload)
        self.items: dict[str, Job] = {}
        self._flush_lock = threading.Lock()
        self._flush_waiting: set[str] = set()

    # ---- starting
    def start(self, folder, argv, title: str, kind: str = 'run', cwd=None, env: dict | None = None,
              on_exit=None) -> Job:
        job = Job(self, str(folder), title, kind)
        job.on_exit = on_exit
        self.items[job.id] = job
        self._trim()
        if isinstance(argv, str):
            argv = shell_argv(argv)
        exe = argv[0] if argv else ''
        if exe and not os.path.isabs(exe) and not shutil.which(exe, path=(env or {}).get('PATH')):
            job.add('stderr', f'{exe} is not installed (or not on PATH), so {title} cannot run.\n')
            self._finish(job, 127)
            return job
        kwargs = {}
        if os.name == 'nt':
            kwargs['creationflags'] = _NO_WINDOW | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        else:
            kwargs['start_new_session'] = True
        try:
            job.proc = subprocess.Popen(argv, cwd=str(cwd or folder), env=env or pyenv.env_for(folder),
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        **kwargs)
        except OSError as exc:
            job.add('stderr', f'Cannot start {title}: {exc.strerror or exc}\n')
            self._finish(job, 127)
            return job
        job.state = 'running'
        self.publish('code.job', job=job.snapshot())
        readers = [threading.Thread(target=self._read, args=(job, job.proc.stdout, 'stdout'), daemon=True),
                   threading.Thread(target=self._read, args=(job, job.proc.stderr, 'stderr'), daemon=True)]
        for t in readers:
            t.start()
        threading.Thread(target=self._wait, args=(job, readers), daemon=True).start()
        return job

    def _read(self, job: Job, pipe, stream: str):
        decoder = __import__('codecs').getincrementaldecoder('utf-8')('replace')
        try:
            while True:
                chunk = os.read(pipe.fileno(), 8192)
                if not chunk:
                    break
                job.add(stream, decoder.decode(chunk))
        except (OSError, ValueError):
            pass
        job.add(stream, decoder.decode(b'', final=True))

    def _wait(self, job: Job, readers):
        code = job.proc.wait()
        for t in readers:
            t.join(timeout=3)
        self._finish(job, code)

    def _finish(self, job: Job, code: int):
        job.code = code
        job.ended = time.time()
        job.state = 'stopped' if job.state == 'stopping' else 'exited'
        self._flush(job)
        self.publish('code.job', job=job.snapshot())
        if job.on_exit:
            try:
                job.on_exit(job)
            except Exception:
                pass

    # ---- output events, at most every 60 ms per job
    def flush_soon(self, job: Job):
        with self._flush_lock:
            if job.id in self._flush_waiting:
                return
            self._flush_waiting.add(job.id)
        t = threading.Timer(0.06, self._flush, args=(job,))
        t.daemon = True
        t.start()

    def _flush(self, job: Job):
        with self._flush_lock:
            self._flush_waiting.discard(job.id)
        for stream, text in job.take_pending():
            self.publish('code.output', job=job.id, folder=job.folder, stream=stream, text=text)

    # ---- control
    def get(self, job_id: str) -> Job:
        job = self.items.get(job_id)
        if job is None:
            raise KeyError('no such job')
        return job

    def write(self, job_id: str, text: str):
        job = self.get(job_id)
        if not job.proc or job.state != 'running':
            raise RuntimeError('the program is not running')
        job.add('stdin', text if text.endswith('\n') else text + '\n')
        try:
            job.proc.stdin.write((text if text.endswith('\n') else text + '\n').encode('utf8'))
            job.proc.stdin.flush()
        except OSError:
            raise RuntimeError('the program does not read input any more')

    def stop(self, job_id: str):
        job = self.get(job_id)
        if not job.proc or job.state != 'running':
            return job.snapshot()
        job.state = 'stopping'
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/T', '/F', '/PID', str(job.proc.pid)], capture_output=True,
                               creationflags=_NO_WINDOW, timeout=10)
            else:
                os.killpg(job.proc.pid, signal.SIGTERM)
                threading.Timer(3.0, self._kill, args=(job,)).start()
        except (OSError, subprocess.SubprocessError):
            try:
                job.proc.kill()
            except OSError:
                pass
        return job.snapshot()

    def _kill(self, job: Job):
        if job.proc and job.proc.poll() is None:
            try:
                os.killpg(job.proc.pid, signal.SIGKILL)
            except OSError:
                pass

    def stop_all(self):
        for job in list(self.items.values()):
            if job.state == 'running':
                self.stop(job.id)

    def list(self, folder: str = '') -> list[dict]:
        return [j.snapshot() for j in self.items.values() if not folder or j.folder == folder]

    def _trim(self, keep: int = 40):
        done = [j for j in self.items.values() if j.state not in ('running', 'starting', 'stopping')]
        for j in sorted(done, key=lambda j: j.started)[:-keep] if len(done) > keep else []:
            self.items.pop(j.id, None)
