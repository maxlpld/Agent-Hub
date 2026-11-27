import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets its own data folder, config and keyring-less credential store."""
    monkeypatch.setenv('AGENT_HUB_DATA', str(tmp_path / 'data'))
    for name in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    from agent_hub import host
    host.set_host(host.Host())
    from agent_hub.backends.security import CredentialStore
    CredentialStore._volatile = {}
    yield
    host.set_host(host.Host())


def pytest_runtest_logstart(nodeid, location):
    if os.environ.get('CI'):
        sys.stderr.write(f'\n>>> {nodeid}\n')
        sys.stderr.flush()
