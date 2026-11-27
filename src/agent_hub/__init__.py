"""Agent Hub — an independent, general-purpose AI assistant engine and desktop app.

* ``agent_hub.host`` — the contract with a host application (SPM Studio, other programs, or none).
* ``agent_hub.core`` — the engine (chats, agents, approvals, queue, usage), shared by every view.
* ``agent_hub.ui`` — the desktop interface (PySide6): standalone window, dockable panel, detached window.

Run standalone with ``agent-hub`` (or ``python -m agent_hub``).
"""
__version__ = '0.2.0'
