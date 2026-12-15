"""Build the document fonts that come with Mona (0.23.2) from tools/font_pack.json.

    python tools/fetch_fonts.py            # → src/agent_hub/resources/fonts/ (skipped when already complete)
    python tools/fetch_fonts.py --check    # exit 1 when the folder is incomplete or a file differs from the list
    python tools/fetch_fonts.py --force    # build again from scratch

Google Fonts families come from npm (``@expo-google-fonts/*``: complete static TTF files, at pinned versions,
checked against their SHA-256). TeX Gyre and Latin Modern come from the TeX fonts of the build machine
(Debian/Ubuntu: ``apt install fonts-texgyre fonts-lmodern``; TeX Live has them too). Every family keeps its
licence file next to its fonts. The folder is not in git: tools/build_dist.py runs this before building the wheel.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / 'tools' / 'font_pack.json'
OUT = ROOT / 'src' / 'agent_hub' / 'resources' / 'fonts'
TEX_DIRS = [Path('/usr/share/texmf/fonts/opentype/public'), Path('/usr/share/texlive/texmf-dist/fonts/opentype/public'),
            Path('/usr/local/texlive/texmf-dist/fonts/opentype/public')]
GUST = """These fonts are distributed under the GUST Font License, which is the LaTeX Project Public License
(LPPL) version 1.3c or later: https://www.gust.org.pl/projects/e-foundry/licenses and
https://www.latex-project.org/lppl/. They may be used, embedded and redistributed freely; changed versions must be
renamed. Copyright: B. Jackowski, J. M. Nowacki (TeX Gyre); B. Jackowski, J. M. Nowacki (Latin Modern), GUST e-foundry.
"""


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def plan() -> dict:
    return json.loads(LIST.read_text(encoding='utf8'))


def expected(spec: dict) -> dict[str, str]:
    """``{relative path in OUT: sha256 or ''}`` of every font file the list asks for."""
    out = {}
    for fam in spec['npm']:
        for style, face in fam['faces'].items():
            out[f'{fam["slug"]}/{Path(face["path"]).name}'] = face['sha256']
    for fam in spec['tex']:
        for style, rel in fam['files'].items():
            out[f'{fam["slug"]}/{Path(rel).name}'] = ''
    return out


def complete(spec: dict) -> list[str]:
    """The problems of the built folder ([] when it is complete)."""
    problems = []
    for rel, digest in expected(spec).items():
        path = OUT / rel
        if not path.is_file():
            problems.append('missing ' + rel)
        elif digest and sha(path) != digest:
            problems.append('changed ' + rel)
    if not (OUT / 'index.json').is_file():
        problems.append('missing index.json')
    return problems


def tex_file(rel: str) -> Path | None:
    for base in TEX_DIRS:
        if (base / rel).is_file():
            return base / rel
    try:
        found = subprocess.run(['kpsewhich', Path(rel).name], capture_output=True, text=True, timeout=30).stdout.strip()
        if found:
            return Path(found)
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def build(spec: dict) -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    index = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for fam in spec['npm']:
            r = subprocess.run(['npm', 'pack', f'{fam["npm"]}@{fam["version"]}', '--silent', '--pack-destination', str(tmp)],
                               capture_output=True, text=True, timeout=600)
            name = (r.stdout.strip().splitlines() or [''])[-1]
            if r.returncode != 0 or not (tmp / name).is_file():
                raise SystemExit(f'npm could not fetch {fam["npm"]}@{fam["version"]}: {r.stderr.strip()[-300:]}')
            unpacked = tmp / fam['slug']
            with tarfile.open(tmp / name) as tar:
                tar.extractall(unpacked, filter='data')
            pkg = unpacked / 'package'
            dest = OUT / fam['slug']
            dest.mkdir()
            files = {}
            for style, face in fam['faces'].items():
                src = pkg / face['path']
                if sha(src) != face['sha256']:
                    raise SystemExit(f'{fam["npm"]}: {face["path"]} is not the file on the list')
                shutil.copyfile(src, dest / src.name)
                files[style] = src.name
            if fam.get('license_file') and (pkg / fam['license_file']).is_file():
                shutil.copyfile(pkg / fam['license_file'], dest / 'LICENSE.txt')
            index.append({'slug': fam['slug'], 'files': files, 'source': f'{fam["npm"]}@{fam["version"]}'})
    for fam in spec['tex']:
        dest = OUT / fam['slug']
        dest.mkdir()
        files = {}
        for style, rel in fam['files'].items():
            src = tex_file(rel)
            if src is None:
                raise SystemExit(f'{rel} was not found: install the TeX fonts first (apt install {fam["debian"]})')
            shutil.copyfile(src, dest / Path(rel).name)
            files[style] = Path(rel).name
        (dest / 'LICENSE.txt').write_text(GUST, encoding='utf8')
        index.append({'slug': fam['slug'], 'files': files, 'source': fam['debian'], 'stand_in_for': fam['stand_in_for']})
    (OUT / 'index.json').write_text(json.dumps({'families': index}, indent=1), encoding='utf8')
    (OUT / 'README.txt').write_text(spec['about'] + '\n', encoding='utf8')


def main(argv=None) -> int:
    args = set(argv if argv is not None else sys.argv[1:])
    spec = plan()
    if '--check' in args:
        problems = complete(spec)
        print('\n'.join(problems) or f'document fonts complete: {len(expected(spec))} files')
        return 1 if problems else 0
    if '--force' not in args and not complete(spec):
        print('document fonts already complete')
        return 0
    build(spec)
    problems = complete(spec)
    if problems:
        print('\n'.join(problems))
        return 1
    size = sum(p.stat().st_size for p in OUT.rglob('*') if p.is_file())
    print(f'document fonts built: {len(expected(spec))} files, {size / 1e6:.1f} MB')
    return 0


if __name__ == '__main__':
    sys.exit(main())
