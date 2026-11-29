"""Install a git pre-push hook that runs tools/ci_local.py and refuses the push when it is red.

    python tools/install_hooks.py

Skip it once (not recommended) with ``git push --no-verify``.
"""
from __future__ import annotations

import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / '.git' / 'hooks' / 'pre-push'
SCRIPT = f'''#!/bin/sh
# Installed by tools/install_hooks.py: run the CI locally before every push.
exec "{sys.executable}" "$(git rev-parse --show-toplevel)/tools/ci_local.py"
'''

if __name__ == '__main__':
    HOOK.write_text(SCRIPT, encoding='utf8')
    HOOK.chmod(HOOK.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f'pre-push hook installed: {HOOK}')
