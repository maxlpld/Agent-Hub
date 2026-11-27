# Integration contract (hosts)

* **Contract version** `agent_hub.host.CONTRACT = (1, 0)`. A host checks `agent_hub.host.compatible((1, 0), (2, 0))`
  and must fall back (e.g. to its own classic assistant) when it is false. Minor versions only add optional
  methods with safe defaults.
* **Pinning.** A host vendors an exact build: `tools/build_dist.py` writes `agent_hub.pin.json` with `version`,
  `commit`, `wheel_sha256` and `tree_sha256` (SHA-256 over every file path and content of `src/agent_hub`).
  SPM-Studio-Private keeps the vendored tree in `addon/agent_hub/` and its build refuses to package when the tree
  hash differs from the pin. Testers never need GitHub access: the package ships inside the host's signed
  extension.
* **Embedding.**

```python
from agent_hub import host
from agent_hub.core import HubCore
from agent_hub.instance import InstanceGuard
from agent_hub.ui.window import HubDock

class MyHost(host.Host):
    name, label = 'myapp', 'My App'
    def colors(self): ...                    # live theme tokens
    def app_folders(self): ...               # always-writable folders
    def base_context(self, workspace, tools): ...

host.set_host(MyHost())
guard = InstanceGuard(host.current().data_dir())
if guard.acquire():
    core = HubCore()
    dock = HubDock(core, main_window)        # docked by default; detach / re-dock keep every state
```

* **Methods** (all optional, defaults in `Host`): `data_dir`, `legacy_data_dirs`, `models_dir`, `colors`,
  `window_icon`, `managed_pi`, `ai_config`, `app_folders`, `workspace`, `base_context`, `agent_allowed_tools`,
  `extra_bin_dirs`, `default_projects`, `judge_port_hook`, `open_setup`, `integrations`, `entitlement_ok`,
  `assistant_state`, `scientific_context`; optional attributes `FOLDERS` (project folder choices) and method
  `classic_histories()` (import of an older assistant).
