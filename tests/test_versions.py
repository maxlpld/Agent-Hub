"""0.6: Agent Hub updated on its own inside a host app. With mocked releases: the newest compatible copy is chosen,
a copy that fails to load falls back to the bundled one, going back works (bundled and previous version), a bundled
copy newer than the user-installed ones wins and the old ones are removed, and a checksum mismatch is refused."""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

from agent_hub import versions


def make_pkg(folder: Path, version: str, contract=(1, 3), broken: bool = False) -> Path:
    pkg = folder / 'agent_hub'
    pkg.mkdir(parents=True)
    body = f"__version__ = '{version}'\n" + ("raise ImportError('broken on purpose')\n" if broken else '')
    (pkg / '__init__.py').write_text(body)
    (pkg / 'host.py').write_text(f'CONTRACT = ({contract[0]}, {contract[1]})\n')
    return pkg


def make_wheel(tmp: Path, version: str, contract=(1, 3)) -> tuple[Path, dict]:
    src = make_pkg(tmp / f'src-{version}', version, contract)
    (src / 'web').mkdir()
    (src / 'web' / 'app.js').write_text('// ui\n')
    wheel = tmp / f'agent_hub-{version}-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'w') as z:
        for p in sorted(src.rglob('*')):
            if p.is_file():
                z.write(p, 'agent_hub/' + p.relative_to(src).as_posix())
        z.writestr(f'agent_hub-{version}.dist-info/METADATA', 'Name: agent-hub\n')
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    pin = {'version': version, 'contract': list(contract), 'wheel_sha256': digest,
           'tree_sha256': versions.tree_sha256(src)}
    return wheel, pin


def install(tmp, root, version, contract=(1, 3)):
    wheel, pin = make_wheel(tmp, version, contract)
    return versions.install_wheel(wheel, pin['wheel_sha256'], pin, root=root, needs=(1, 3))


def test_newest_compatible_copy_is_chosen(tmp_path):
    root = tmp_path / 'versions'
    bundled = versions.package_info(make_pkg(tmp_path / 'bundled', '0.6.0'))
    install(tmp_path, root, '0.6.2')
    install(tmp_path, root, '0.6.1')
    picked = versions.select(bundled, (1, 3), root)
    assert picked['chosen']['version'] == '0.6.2' and picked['chosen']['source'] == 'user'
    # a newer copy with another major contract, or one written for a newer minor than it provides, is skipped
    standalone = [dict(versions.package_info(make_pkg(tmp_path / 'sa', '0.9.0', (2, 0))), source='standalone'),
                  dict(versions.package_info(make_pkg(tmp_path / 'sb', '0.8.0', (1, 2))), source='standalone')]
    assert versions.select(bundled, (1, 3), root, standalone)['chosen']['version'] == '0.6.2'
    newer = [dict(versions.package_info(make_pkg(tmp_path / 'sc', '0.7.0', (1, 4))), source='standalone')]
    assert versions.select(bundled, (1, 3), root, newer)['chosen']['source'] == 'standalone'
    # an unfinished unpacking (no verified manifest) is never used
    make_pkg(root / '0.9.9', '0.9.9')
    assert [i['version'] for i in versions.installed(root)] == ['0.6.2', '0.6.1']


def test_checksum_and_pin_mismatches_are_refused(tmp_path):
    root = tmp_path / 'versions'
    wheel, pin = make_wheel(tmp_path, '0.6.5')
    with pytest.raises(ValueError, match='Checksum mismatch'):
        versions.install_wheel(wheel, '0' * 64, pin, root=root)
    with pytest.raises(ValueError, match='pin'):
        versions.install_wheel(wheel, pin['wheel_sha256'], dict(pin, wheel_sha256='1' * 64), root=root)
    with pytest.raises(ValueError, match='files do not match'):
        versions.install_wheel(wheel, pin['wheel_sha256'], dict(pin, tree_sha256='2' * 64), root=root)
    with pytest.raises(ValueError, match='host contract'):
        versions.install_wheel(wheel, pin['wheel_sha256'], pin, root=root, needs=(2, 0))
    assert versions.installed(root) == [] and not list(root.glob('.staging*'))


def test_download_for_a_host_checks_sums_and_pin(tmp_path, monkeypatch):
    from agent_hub import updates
    wheel, pin = make_wheel(tmp_path, '0.6.7')
    data = wheel.read_bytes()
    files = {'w': data, 'sums': f'{hashlib.sha256(data).hexdigest()}  {wheel.name}\n'.encode(),
             'pin': json.dumps(pin).encode()}
    monkeypatch.setattr(updates, '_get', lambda url, timeout=20.0: files[url])
    release = {'version': '0.6.7', 'wheel': 'w', 'wheel_name': wheel.name, 'sums': 'sums', 'pin': 'pin'}
    root = tmp_path / 'versions'
    info = updates.install_for_host(release, tmp_path / 'dl', (1, 3), root=root)
    assert info['version'] == '0.6.7' and (root / '0.6.7' / 'agent_hub' / 'web' / 'app.js').exists()
    files['w'] = data + b'tampered'
    with pytest.raises(ValueError, match='Checksum mismatch'):
        updates.install_for_host(dict(release, version='0.6.8'), tmp_path / 'dl2', (1, 3), root=root)


def test_rollback_and_return_to_the_bundled_version(tmp_path):
    root = tmp_path / 'versions'
    bundled = versions.package_info(make_pkg(tmp_path / 'bundled', '0.6.0'))
    install(tmp_path, root, '0.6.1')
    install(tmp_path, root, '0.6.2')
    install(tmp_path, root, '0.6.3')
    removed = versions.cleanup('0.6.0', root)
    assert removed == ['0.6.1']                                # the newest and the previous one are kept
    versions.set_choice('bundled', root)
    assert versions.select(bundled, (1, 3), root)['chosen']['source'] == 'bundled'
    assert [i['version'] for i in versions.installed(root)] == ['0.6.3', '0.6.2']     # kept for going back
    versions.set_choice('0.6.2', root)
    assert versions.select(bundled, (1, 3), root)['chosen']['version'] == '0.6.2'
    versions.set_choice('newest', root)
    assert versions.select(bundled, (1, 3), root)['chosen']['version'] == '0.6.3'
    # installing a version after choosing the bundled one means: use it
    versions.set_choice('bundled', root)
    install(tmp_path, root, '0.6.4')
    assert versions.read_state(root)['choice'] == 'newest'


def test_bundled_newer_than_user_installed_wins_and_old_ones_go(tmp_path):
    root = tmp_path / 'versions'
    install(tmp_path, root, '0.6.1')
    install(tmp_path, root, '0.6.2')
    bundled = versions.package_info(make_pkg(tmp_path / 'bundled', '0.7.0'))      # the host's update brought 0.7.0
    assert versions.select(bundled, (1, 3), root)['chosen']['source'] == 'bundled'
    assert sorted(versions.cleanup('0.7.0', root)) == ['0.6.1', '0.6.2']
    assert versions.installed(root) == []


ACTIVATE = textwrap.dedent('''
    import importlib.util, json, sys
    spec = importlib.util.spec_from_file_location('hub_versions', sys.argv[1])
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    res = mod.activate(sys.argv[2], (1, 3), root=sys.argv[3], use_standalone=False)
    import agent_hub
    res['imported'] = agent_hub.__version__
    res['file'] = agent_hub.__file__
    print(json.dumps(res))
''')


def _activate(tmp_path, bundled_pkg, root):
    script = tmp_path / 'activate.py'
    script.write_text(ACTIVATE, encoding='utf8')
    done = subprocess.run([sys.executable, '-I', str(script), str(Path(versions.__file__)), str(bundled_pkg),
                           str(root)], capture_output=True, text=True, timeout=60, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_activate_loads_the_chosen_copy_and_falls_back_on_failure(tmp_path):
    root = tmp_path / 'versions'
    bundled = make_pkg(tmp_path / 'bundled', '0.6.0')
    res = _activate(tmp_path, bundled, root)
    assert res['source'] == 'bundled' and res['imported'] == '0.6.0' and res['note'] == ''
    install(tmp_path, root, '0.6.1')
    res = _activate(tmp_path, bundled, root)
    assert res['source'] == 'user' and res['imported'] == '0.6.1' and str(root) in res['file']
    # a user-installed copy that fails to load: back to the bundled one, said in one line, not tried again
    wheel, pin = make_wheel(tmp_path, '0.6.2')
    versions.install_wheel(wheel, pin['wheel_sha256'], pin, root=root)
    (root / '0.6.2' / 'agent_hub' / '__init__.py').write_text("__version__ = '0.6.2'\nraise ImportError('x')\n")
    res = _activate(tmp_path, bundled, root)
    assert res['imported'] == '0.6.0' and res['source'] == 'bundled'
    assert res['note'].startswith('Agent Hub 0.6.2 could not be loaded') and res['note'].count('.') <= 6
    assert '0.6.2' in versions.read_state(root)['failed']
    res = _activate(tmp_path, bundled, root)
    assert res['imported'] == '0.6.1' and res['note'] == ''      # the failed copy is skipped from now on
