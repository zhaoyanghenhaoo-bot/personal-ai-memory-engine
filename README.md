# Personal AI Memory Engine (PAME)

**Your memory. Your data. Any AI.**

[简体中文](README.zh-CN.md) · [Release notes](RELEASE.md) · [Contributing](CONTRIBUTING.md)

Keep a readable archive across assistants. A decision can change without erasing
what you originally wrote. Trace a correction back to a message, inspect its
branch, and publish selected records to a Notion workspace you control.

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

Use a fresh checkout and a virtual environment on macOS with Python 3.9+.
The package uses the standard library at runtime. Building requires setuptools.
From the checkout, run

```sh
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
a private store in `~/.pame` with no watcher or network calls. Set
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

Create your own internal integration with read, insert and update permissions.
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
continuous voice capture or autonomous semantic model is included.

Secret detection is heuristic. Local files are unencrypted. Use disk encryption,
restrict backups, and never commit the store. Publishing sends eligible content
to Notion. No runtime telemetry or AI subscription is required.

**Why is the queue blocked?** Check permissions and remote edits. Reconcile an
uncertain append before retrying. **Why is a message missing?** Check the
whitelist, journal schema and partial lines. Missing timestamps and branch
relationships remain unknown.

macOS is the primary tested platform. Linux is unverified and lacks this
launchd workflow. Windows is unsupported because the worker uses POSIX locks.
Roadmap: sandbox provisioning tests, English output labels, portable event
backends and richer source-specific attachment support.

MIT. See [license](LICENSE) and [provenance](NOTICE.md).
