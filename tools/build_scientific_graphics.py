#!/usr/bin/env python3
"""Turn a Scientific Graphics kit folder into Mona's bundled copy (no network).

    python tools/build_scientific_graphics.py <kit folder> [--check]

``<kit folder>`` holds ``mona-assets.json``, ``mona-layouts.json`` and ``SPM-Kit/`` (the supplied implementation
kit). The script writes ``src/agent_hub/resources/scientific_graphics/``:

* ``kit.json``: the palette (``Palette.json`` is the source of truth), the symbols (filled and outline variants
  paired), the surface frames (material, face, description, inset of the scan) and the ready-made layouts with their
  geometry. Lattices are stored once, as the SVG files of ``surfaces/``, and referenced from the layouts by name.
* ``symbols/*.svg`` and ``surfaces/*.svg``: the approved SVGs, byte for byte, under plain ASCII file names
  (``KCl(111) K⁺.svg`` → ``kcl-111-k-plus.svg``); the labels keep every character.
* ``Palette.json``, ``SPM.gpl``, ``Plots/*.mplstyle`` and ``Surfaces.csv``, unchanged.

Nothing personal goes into a public repository: the sample author and institution lines of the layouts become
neutral placeholders. ``--check`` only verifies that the bundled copy matches what the kit would produce.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'src' / 'agent_hub' / 'resources' / 'scientific_graphics'

# what each colour stands for in the kit (its README); the names and hex codes come from Palette.json
ROLES = {'Copper': 'RT nc-AFM', 'Cobalt': 'LT nc-AFM', 'Tide': 'STM', 'Fern': 'Deposition', 'Mulberry': 'Heating',
         'Iris': 'Sputtering', 'Ink': 'Text', 'Slate': 'Secondary text', 'Seafoam': 'Rule and highlight',
         'Mist': 'Panel background', 'Paper': 'Background', 'Berry': 'Emphasis'}
LABELS = {'rt-nc-afm': 'RT nc-AFM', 'lt-nc-afm': 'LT nc-AFM', 'stm': 'STM', 'co-tip': 'CO tip',
          'ag-sputtering': 'Ag⁺ sputtering', 'rf-heater': 'RF heater'}
KEYWORDS = {'ag-sputtering': 'silver ion Ag+ sputter clean', 'sputtering': 'ion sputter clean argon',
            'annealing': 'heating anneal temperature', 'rf-heater': 'heating radio frequency',
            'evaporator-deposition': 'evaporation molecule deposit', 'spray-deposition': 'electrospray deposit',
            'co-tip': 'carbon monoxide functionalised tip', 'rt-nc-afm': 'room temperature atomic force microscopy',
            'lt-nc-afm': 'low temperature atomic force microscopy', 'stm': 'scanning tunnelling microscopy',
            'lattice': 'crystal surface atoms', 'probe': 'tip cantilever', 'bias': 'voltage', 'spectrum': 'spectroscopy'}
PERSONAL = [(re.compile(r'^.*\s/\s+Surface physics$'), 'Author name    /    Research group'),
            (re.compile(r'^Department of .*\s/\s.*$'), 'Department    /    Institution'),
            (re.compile(r'^.*\s·\s+Co-authors$'), 'Author name    ·    Co-authors')]
SUPERSCRIPTS = {'⁺': '-plus', '⁻': '-minus'}


def slug(name: str) -> str:
    """A plain ASCII file stem: ``KCl(111) K⁺`` → ``kcl-111-k-plus``."""
    text = name
    for mark, word in SUPERSCRIPTS.items():
        text = text.replace(mark, word)
    return re.sub(r'-+', '-', re.sub(r'[^a-z0-9]+', '-', text.lower())).strip('-')


def symbol_label(sid: str) -> str:
    base = sid[:-5] if sid.endswith('-line') else sid
    for key, label in LABELS.items():
        if base == key:
            return label
        if base.startswith(key + '-'):
            return f'{label} {base[len(key) + 1:]}'
    if base.startswith('panel-'):
        return 'Panel ' + base[6:]
    return base.replace('-', ' ').capitalize()


def neutral(text: str) -> str:
    for pattern, replacement in PERSONAL:
        if pattern.match(text):
            return replacement
    return text


def build(kit: Path) -> dict[str, bytes]:
    """Relative path → content of every bundled file."""
    assets = json.loads((kit / 'mona-assets.json').read_text(encoding='utf8'))
    layouts = json.loads((kit / 'mona-layouts.json').read_text(encoding='utf8'))
    palette = json.loads((kit / assets['palette']).read_text(encoding='utf8'))
    files: dict[str, bytes] = {}
    ids = {s['id'] for s in assets['symbols']}
    symbols = []
    for s in assets['symbols']:
        sid = s['id']
        outline = sid.endswith('-line')
        base = sid[:-5] if outline else sid
        files[f'symbols/{sid}.svg'] = (kit / s['svg']).read_bytes()
        group = s['group']
        if group == 'Outline':                       # an outline symbol belongs to the group of its filled twin
            group = next((x['group'] for x in assets['symbols'] if x['id'] == base), group)
        elif group.endswith(' outline'):
            group = group[:-8]
        symbols.append({'id': sid, 'label': symbol_label(sid), 'group': group,
                        'variant': 'outline' if outline else 'filled',
                        'pair': (base if outline else sid + '-line') if (base if outline else sid + '-line') in ids
                        else '', 'file': f'symbols/{sid}.svg',
                        'keywords': KEYWORDS.get(base, '')})
    described = {}
    with open(kit / 'SPM-Kit' / 'Surfaces.csv', encoding='utf8', newline='') as f:
        for row in csv.DictReader(f):
            described[Path(row['Filename']).stem] = row['Description']
    frame = next(x for x in layouts if any(i['k'] == 'lattice' for i in x['items']))
    surfaces = []
    for s in assets['surfaces']:
        name = slug(s['label'])
        files[f'surfaces/{name}.svg'] = (kit / s['svg']).read_bytes()
        surfaces.append({'id': name, 'label': s['label'], 'material': s['material'], 'face': s['face'],
                         'description': described.get(s['label'], ''), 'file': f'surfaces/{name}.svg'})
    out_layouts = []
    for entry in layouts:
        kinds = {i['k'] for i in entry['items']}
        if 'lattice' in kinds:
            continue                                  # one frame geometry for every surface (kit.json: "frame")
        items = []
        for i in entry['items']:
            item = {k: v for k, v in i.items() if k != 'svg'}
            if item['k'] == 'text':
                item['t'] = neutral(item['t'])
            items.append(item)
        name = entry['name']
        kind = 'poster' if name.startswith('A0') else ('slide' if (entry['w'], entry['h']) == (1200, 675) else 'block')
        out_layouts.append({'id': slug(name), 'name': name.replace(' • ', ': '), 'kind': kind, 'w': entry['w'],
                            'h': entry['h'], 'items': items})
    kit_json = {
        'version': assets['version'],
        'palette': [{'name': name, 'hex': value.upper(), 'role': ROLES.get(name, '')} for name, value in palette.items()],
        'symbols': symbols, 'surfaces': surfaces,
        'frame': {'w': frame['w'], 'h': frame['h'],
                  'items': [{k: v for k, v in i.items() if k not in ('svg', 'n')} for i in frame['items']]},
        'layouts': out_layouts,
    }
    files['kit.json'] = (json.dumps(kit_json, ensure_ascii=False, indent=1) + '\n').encode('utf8')
    files['Palette.json'] = (kit / assets['palette']).read_bytes()
    for rel in ('SPM.gpl', 'Surfaces.csv', 'Plots/Methods.mplstyle', 'Plots/SPM.mplstyle'):
        files[rel] = (kit / 'SPM-Kit' / rel).read_bytes()
    return files


def main(argv: list[str]) -> int:
    check = '--check' in argv
    args = [a for a in argv if not a.startswith('--')]
    if not args:
        print(__doc__)
        return 2
    files = build(Path(args[0]))
    if check:
        bad = [rel for rel, data in files.items() if not (OUT / rel).is_file() or (OUT / rel).read_bytes() != data]
        print('scientific graphics: ' + ('up to date' if not bad else 'differs: ' + ', '.join(bad[:8])))
        return 1 if bad else 0
    for folder in ('symbols', 'surfaces', 'Plots'):
        if (OUT / folder).is_dir():
            shutil.rmtree(OUT / folder)
    for rel, data in files.items():
        target = OUT / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    sums = '\n'.join(f'{hashlib.sha256(data).hexdigest()}  {rel}' for rel, data in sorted(files.items())) + '\n'
    (OUT / 'SHA256SUMS').write_text(sums, encoding='utf8')
    print(f'scientific graphics: {len(files)} files in {OUT.relative_to(ROOT)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
