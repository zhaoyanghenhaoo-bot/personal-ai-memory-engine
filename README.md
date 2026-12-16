# Personal AI Memory Engine (PAME)

**Your memory. Your data. Any AI.**

### Bring your memory to the AI assistants you use.

[简体中文](README.zh-CN.md) · [Beginner setup](docs/getting-started.md) · [ChatGPT & Dot setup](docs/assistant-setup.md) · [Release notes](RELEASE.md)

`macOS` · `Python 3.9+` · `Local-first` · `MIT License`

Today you plan a project with ChatGPT. Tomorrow you continue the work in Codex. Next month you may use a different AI assistant.

Why should you introduce yourself, rebuild context and explain old decisions every time you switch assistants?

**PAME is a local-first personal memory engine for AI assistants.** Organize the conversations, knowledge, preferences, decisions and corrections worth keeping into a durable archive you control. Share relevant memory between authorized, capable assistants through supported workflows. Stay entirely local or connect your own Notion workspace so your knowledge can outlive any one chat interface.

## What can you do with PAME?

| Capability | Why it matters |
| --- | --- |
| Durable memory | Keep project progress, personal context, learning and important events. |
| Cross-assistant workflows | Use a common memory system across ChatGPT, Dot, Codex and other supported routes. |
| Traceable evidence | Follow a conclusion back to its topic, original wording, source IDs and available branches. |
| Correctable facts | Update current claims without overwriting authorized source evidence or prior revisions. |
| Fidelity tiers | Use P0/P1/P2 policies to distinguish critical topics, important details and lightweight summaries. |
| Data ownership | Readable Markdown, SQLite and optional user-owned Notion; local use needs no AI subscription. |
| Privacy control | No watcher on install. Choose what to import, which session to authorize and what to publish. |

### Example use cases

- **Long-running projects:** decide on a design with one assistant, retrieve relevant decisions and evidence with another, and preserve later changes as revisions.
- **Learning and daily life:** keep long-term plans, stable preferences and confirmed facts, then retrieve relevant topics instead of loading every past chat.
- **Changing assistants:** organize supported exported chat history into readable local records and let authorized assistants retrieve selected context when needed.

These are use cases, not promises of automatic account-wide collection. Proactive retrieval and capture depend on consent, host tools and actual execution.

## Platform support: engine vs. memory access

**macOS is the supported local runtime for v1.0.0.** Cross-assistant memory access does not imply that the engine is portable to every operating system.

| Platform | Local PAME engine | Notion memory via an authorized assistant |
| --- | --- | --- |
| macOS | Supported; primary tested platform | Depends on host connection and permissions |
| Windows | Not supported yet | Possible with a capable host |
| Linux | Some core modules may work; not validated | Same |
| iPhone / iPad | No local engine | Same |
| Android | No local engine | Same |
| Web browser | No in-browser engine | Same |

Local automation uses macOS `launchd`, `kqueue` and Keychain, and relies on POSIX `fcntl` locks. CI runs on macOS with Python 3.12. The package declares Python 3.9 as its minimum; new users should prefer Python 3.12. Windows, Linux and container deployment remain roadmap items.

## System architecture: multiple assistants, one memory system

```mermaid
flowchart TD
    A[ChatGPT / Dot] -->|Authorized host connection| B[Your Notion workspace]
    C[Codex on macOS] -->|Pinned session journal| D[Local PAME engine]
    E[Claude Code / other assistants] -->|Reviewed staging or explicit submission| D
    A -->|Explicit structured submission fallback| D
    D --> F[Markdown source archive]
    D --> G[SQLite index and revisions]
    D -->|Optional publishing| B
    B --> H[Topic records / optional Memories]
    B --> I[Memory Registry]
    B --> J[Guide / Skill]
    B -.->|Authorized memory retrieval| A
```

**Two capture routes:** engine-managed records live locally and may be published to the Registry; an authorized assistant may also write topic records directly into the user's Notion workspace from an accessible conversation. Direct Notion writes are not automatically mirrored back to the local store. When host tools are unavailable, use explicit structured submission. Keep one content master per event rather than independent duplicate archives.

## Choose your starting path

| I want to… | Start here |
| --- | --- |
| Try it without a cloud account | Install → `pame setup` → submit fictional examples |
| Organize past chats | Offline history import; review before any publishing |
| Give ChatGPT / Dot durable context | Configure your Notion → generate V4.0 instructions → grant host access and consent |
| Archive a selected Codex session | Review exclusion policy → authorize a single journal → optionally start the worker |

New to terminals and Python? Start with the [beginner setup and first check](docs/getting-started.md).

## How a record travels

```mermaid
flowchart LR
  A[Selected files or pinned journal] --> B[Visible text and source IDs]
  B --> C[Policy and evidence checks]
  C --> D[SQLite versions and local text]
  D --> E[Markdown index]
  D --> F[Optional Notion Registry]
  F --> G[Linked short summaries]
```

Read a short summary first, open its topic next, and follow the source ID when
exact wording matters. For engine-managed records, the published Registry record is the content master.
Local text remains evidence. A derived summary should cite its master ID,
revision and hash. A conflicting local or remote edit requires review.

## Quick start

Use macOS and Python 3.9+ (3.12 recommended). Runtime dependencies are limited to the standard library; building requires setuptools. The repository must be accessible to your account until it is public. Run:

```sh
git clone https://github.com/zhaoyanghenhaoo-bot/personal-ai-memory-engine.git
cd personal-ai-memory-engine
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pame setup
pame submit --file examples/capture_fictional_v1.json
pame submit --file examples/capture_fictional_v2.json
pame status
```

The two fixtures illustrate a correction. Submit v2 again to see an unchanged
receipt. Fictional inputs stay outside the real Markdown archive. Setup creates
a private store in `~/.pame` with no watcher or network calls. Installation may need network access to fetch build dependencies. Set
`PAME_HOME` to a new empty directory outside the checkout before setup to
change it. Keep the same location in subsequent shells.

## Import a past chat

```sh
python examples/make_demo.py "$HOME/pame-demo.zip"
pame history "$HOME/pame-demo.zip"
```

Replace the demo with a supported ChatGPT mapping JSON or ZIP containing
conversations JSON. The offline importer writes a separate history ledger,
JSONL and Markdown under `history/`. It preserves node versions and branches.
It does not automatically publish history. Inspect issue counts for unsupported
schemas and attachments. Large JSON members may require substantial RAM.

## Submit a new decision

Copy the example structure, choose new stable input and message IDs, set
`fictional` to false and start at revision 1. Preserve the source conversation,
role, exact text, time or null and supplied parents. Increment the revision
when updating a record. A correction must cite an exact quote and the claim
it supersedes. Use the same input ID across revisions.

```sh
pame submit --file decision.json
pame submit --file decision.json --archive-real
pame submit --file decision.json --archive-real --publish
```

The first command previews real data. The second stores it locally. The third
also publishes the record. Manual submissions run immediately. Retry the same
file after a network error. The background retry queue applies to journal events.
Structured MCP input wraps the JSON in `structuredContent.memory_input`.
For a single user message, put JSON metadata in a fenced `memory-meta` block,
replace messages with one markdown_message object without text, and follow
the fence with the exact body. See [input parser](memory_engine/capture_protocol.py).

## Optional Notion and assistant setup

Follow the [beginner Notion setup](docs/getting-started.md#4-optional-connect-your-own-notion) to create your own internal integration with read, insert and update permissions.
Connect it to a dedicated empty parent page. Obtain the workspace UUID and
parent page UUID. In a private shell export PAME_NOTION_TOKEN using a secret
manager or create a generic password in macOS Keychain Access with service
`PAME.Public.Notion` and account `internal-integration`. Use Keychain for
launchd. Never put the token in a file tracked by Git.

```sh
pame notion --workspace "$WORKSPACE_ID" --parent "$PARENT_ID"
```

This writes a Registry, a memory index and category navigation pages under
that parent. Category pages link to the Registry. Filter by Category there.
The command regenerates templates with workspace links. Copy them before
customizing. If a create receipt is uncertain, inspect the remote parent and
the local navigation manifest before another attempt. Do not clear markers
to force a retry. Fresh-workspace provisioning needs live sandbox validation.

### Full V4.0 assistant workflow (ChatGPT and Dot)

Setup and Notion configuration now generate eight bilingual V4.0 files in your private store's `templates/v4/`: Agent Operating Guide, Personal Memory Skill, ChatGPT Instructions and Dot Instructions. Follow the [assistant setup tutorial](docs/assistant-setup.md) to publish the two reference pages, generate instructions with your actual page links and optionally enable ongoing consent. `pame templates` refreshes the generated files without installing a connector, modifying assistant settings or starting a watcher. Existing stores can use the same command.

With an authorized Notion-connected host, proactive capture can happen within an accessible conversation. This is separate from local background capture. Direct Notion topic records are cloud-only until separately imported and verified; native Memories is optional and not provisioned by PAME. An assistant without write tools can prepare explicit structured input. Voice and automatic invocation depend on the host; no guaranteed post-call trigger or universal transcript capture. Keep generated files private.

## Capture and management

| Client | Available path | Boundary |
| --- | --- | --- |
| Codex on macOS | One pinned local JSONL journal, kqueue and optional login agent | Requires compatible local records and file permissions |
| ChatGPT and Dot | V4.0 proactive conversation-level workflow with authorized Notion tools; explicit JSON/MCP submission fallback | Host-dependent; no background capture or automatic local mirror of direct writes |
| Claude Code | Pinned transcript adapter or explicit hook payload | Staging only, no hook installed |
| Claude desktop and other clients | Explicit structured file | No account-wide history access |

```sh
pame authorize --thread "$THREAD_ID" --journal "$JOURNAL"
pame sync
pame install
pame start
pame status
pame recent
pame pending
pame pause
pame resume
pame stop
pame uninstall
```

Authorization includes the existing journal from the beginning. Add
`--publish` to authorize Registry publishing after Notion setup. Use
`pame sync` while stopped. While running, the worker handles new events.
Keep the virtual environment in place. One public LaunchAgent per macOS user.
Use `pame whitelist list`, `disable-current` or `enable-current` after setup.
Pause and stop preserve data. Resume catches up on recorded activity.
Use `pame retry` only after resolving the cause. Uninstall removes the agent,
then `python -m pip uninstall personal-ai-memory-engine` removes the package.
Back up the store separately. Neither command deletes your archive.

For Claude Code, add a session ID key under claude_sessions in
`02-Processed/runtime-v1/settings.json` with enabled true and the exact path.
Use `pame capture-claude --session-id ID --path FILE` or pass a compatible
hook payload to `pame hook-claude` on stdin. Review staged output before submit.

## Policy, privacy and limits

Edit `policy.json` before capture. priority_people and priority_projects
are literal P0 matches, never identity proof. P0 retains full visible context,
P1 preserves important project detail and P2 uses labeled extracts. Set
default_priority for unspecified inputs. Choose category navigation from the
seven built-in keys. Some generated labels remain Chinese. exclude_terms
holds matching archive inputs. This does not redact raw journals, private
staging or the separate history importer. Review files before importing.
Image transcription and historical AI interpretation are distinct input
fields. Unreviewed references are withheld. No bundled OCR, speech recorder,
continuous voice capture or autonomous semantic model is included. Assistant-assisted transcription and semantic analysis depend on the host. This source snapshot has domain-specific default image exclusions; review `memory_engine/image_memory_policy.json` and import behavior before relying on them.

Secret detection is heuristic. Local files are unencrypted. Use disk encryption,
restrict backups, and never commit the store. Publishing sends eligible content
to Notion. No runtime telemetry or AI subscription is required.

**Why is the queue blocked?** Check permissions and remote edits. Reconcile an
uncertain append before retrying. **Why is a message missing?** Check the
whitelist, journal schema and partial lines. Missing timestamps and branch
relationships remain unknown.

## Roadmap

| Proposed version | Direction |
| --- | --- |
| v1.0.0 | macOS first release; better docs, V4.0 assistant workflows and fresh Notion workspace validation |
| v1.1.0 | Windows service, event, credential and locking adapters with platform tests |
| v1.2.0 | Linux and Docker deployment, runtime and permission isolation |
| v1.3.0 | A friendlier local management interface and diagnostics |
| v2.0.0 | Multi-device sync, conflict handling and richer cross-platform automation |

This is a proposed roadmap, not a delivery commitment. Priorities depend on tests and community feedback. More English output labels, attachment handling and user-controlled synchronization remain useful areas of work.

## Contributing

If PAME is useful to you, consider starring the project, opening an issue or contributing. Include the version, operating system, redacted errors and a minimal reproducible example. Never attach private archives, credentials or real workspace configurations. See [contributing](CONTRIBUTING.md).

MIT; see the [license](LICENSE) and [provenance](NOTICE.md) for the scope of the grant. ChatGPT, Codex, Dot, Claude and Notion identify integration paths, not endorsement or official affiliation.
