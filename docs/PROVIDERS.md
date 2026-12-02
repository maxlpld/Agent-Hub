# Accounts, agents and models

| Agent or model | Sign-in | Chat | Agent tools | Approvals | Model discovery | Usage reported | Quota / reset |
|---|---|---|---|---|---|---|---|
| Pi (own or host-managed) | Pi's own accounts (OAuth / API keys in `~/.pi`) | ✓ | ✓ files, shell, extensions | ✓ approval gate (`pi -e`) | Pi / router config | ✓ per message (`message_end.usage`) | not available |
| Claude Code | its own sign-in (Pro/Max subscription or API) | ✓ | ✓ | ✓ permission-prompt MCP tool; plan mode in brainstorming | from Claude Code | ✓ `result.usage`, cost | not available |
| Codex | its own sign-in (ChatGPT plan or API) | ✓ | ✓ | sandbox only (cannot ask mid-run); read-only in brainstorming | from Codex config | ✓ `turn.completed.usage` | not available |
| Ollama | local endpoint | ✓ streamed | — | — | ✓ `/api/tags` | ✓ tokens, tokens/s, TTFT | n/a (local) |
| LM Studio, llama.cpp, custom | OpenAI-compatible endpoint (local or HTTPS) | ✓ | — | — | ✓ `/models` | if the server returns `usage` | n/a |
| OpenAI, OpenRouter, Mistral, DeepSeek | API key (keyring) | ✓ | — | — | ✓ `/models` | ✓ `usage` | see the provider's usage page |
| Anthropic | API key | ✓ | — | — | ✓ `/models` | ✓ | console usage page |
| Gemini | API key | ✓ | — | — | ✓ `/models` | ✓ `usageMetadata` | provider console |
| claude.ai / chatgpt.com websites | — | — | — | — | — | — | — |

Notes:

* A **website subscription is not an API**. Agent Hub uses only supported interfaces: the official CLIs (Claude
  Code, Codex), Pi's own provider sign-ins, API keys and local servers. It never reads browser cookies or private
  website endpoints, and it cannot see website conversations, projects or memory.
* **Subscription quotas** (five-hour / weekly windows, remaining usage, reset times) are not exposed to these
  tools by the providers; they are shown as *Not available from provider*. Locally observed usage is shown per
  account with its source (reported vs estimated).
* **GitHub Copilot, Gemini CLI, …**: not integrated in 0.2 (no supported non-interactive approval protocol has
  been verified). Use them through Pi providers where Pi supports them.
