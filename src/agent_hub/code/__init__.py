"""Mona's Code page (0.13), Qt-free: a light editor's engine side.

- ``files``: browse, read, write, create, rename and delete files inside an opened folder (never outside it).
- ``pyenv``: find the folder's virtual environment (``.venv``), create one, list, install and remove packages.
- ``jobs``: run a file or a terminal command in the folder (inside its venv), streaming the output as events.
- ``review``: what an agent changed in the folder since you last accepted, per hunk; accept or reject each one.
- ``produced``: the files an agent created or changed during a turn (shown as cards under the reply in a chat).
- ``service``: ties these together for the API (opened folders, permissions, live change notices).
"""
from .service import CodeService  # noqa: F401
