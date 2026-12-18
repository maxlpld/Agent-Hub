# Glossary

One word per concept, used the same way everywhere: in the app, the web interface, tooltips, the guides and the
messages the assistant shows. A test (`tests/test_glossary_07.py`) fails when a banned synonym appears in a
user-visible string or a user guide. The machine-readable list is `src/agent_hub/glossary.py`.

| Term | Meaning | Do not write |
|---|---|---|
| **Engine** | The part of Mona that runs the AI work: chats, agents, approvals, calendar and to-do. It runs inside the app, in the background on this computer, or on your server. | backend, host engine, hub engine, core |
| **Server** | A computer of yours, other than this one, that runs the engine (a home server or a VPS). | remote agent, remote engine, host |
| **Device** | A phone, tablet or PC paired with a server, so it can use that server's engine. | client, paired client |
| **Account** | A cloud AI subscription (Claude, ChatGPT) or an API key, or a local model server you added. | connection, provider connection, backend |
| **Agent** | A specialist (Searcher, Reader, Writer, Reviewer …) that a model works as; picked in the message box or named with @. Claude Code and Codex are the AI programs that use tools and work on your files. | bot, autonomous assistant |
| **Model** | One AI model an account gives access to (Claude Sonnet, GPT-5, a local Llama …). | LLM, backend, engine (for a model) |
| **Model** | The AI that answers a chat, with its version and effort, chosen by you in the message box (0.24: Mona never chooses one). | auto-router, dispatch |
| **Approval** | Your OK for one action an agent wants to take (run a command, change a file, send something). | permission request, confirmation prompt |
| **Full access** | Agents run file and shell tools without asking for approval. Sending anything still asks. | autonomy mode, yolo mode, unrestricted mode |

## Where the AI runs (the three modes)

| Choice | Stored value | What it means |
|---|---|---|
| **Cloud only (no agents)** | `direct` (and `''` before the first-run setup) | Chat with cloud or local models. No agents, no file tools. |
| **This computer** | `local` | The engine runs in the background on this computer, with every agent. |
| **My server** | `remote` | The engine runs on your server; this app is a device of that server. |

## Words that are fine

- *Connection* only for a network link: "Test connection", "no internet connection".
- *Client* only in the technical names of other products: "OAuth client id", "client secret", "mail client".
- *Provider* for the company behind a model or a meeting link (Anthropic, Zoom).
- *Host app* for the program Mona is shown in (for example SPM Studio).

## Writing rules for settings

- Page header: one sentence, about 12 words at most, saying what the page is for.
- Option label: at most 4 words, plain.
- Option description: one line (at most about 140 characters), concrete, saying what changes for you. No "Note
  that", "This allows you to", "seamlessly", "leverage", and no repeating the label.
- Ports, addresses, paths and flags go in a collapsed **Advanced** section of their page.
- Long explanations go in a guide, opened with **Learn more**; never as paragraphs in a settings page.
- Defaults are shown and sensible: a new user can leave everything as it is.
