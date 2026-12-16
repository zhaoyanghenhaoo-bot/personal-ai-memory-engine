# PAME: beginner setup and first use (macOS)

[简体中文](getting-started.zh-CN.md) · [Home](../README.md) · [V4.0 assistant setup](assistant-setup.md)

No programming experience is required to follow this guide. First create an entirely local memory store with fictional data, then optionally connect Notion and AI assistants. macOS is the supported v1.0.0 runtime; do not use this guide as a supported Windows or Linux installation procedure.

## 1. Install Python, open Terminal and get the source

1. Visit [Python's official macOS downloads](https://www.python.org/downloads/macos/), select a suitable Python 3.12 installer, and follow the `.pkg` prompts. The package declares Python 3.9 as its minimum; 3.12 matches CI and is recommended.
2. Press `Command + Space`, search for Terminal and open it. Paste the commands one by one and press Return; do not copy the code-fence markers.
3. Run `python3 --version` to check that Python 3.9 or newer is available. If needed, reopen Terminal and consult Python's official installation instructions.
4. Open the [PAME repository](https://github.com/zhaoyanghenhaoo-bot/personal-ai-memory-engine), choose `Code → Download ZIP`, and extract it to Downloads or your own code folder. Private previews require repository access. Alternatively, use Git (accept the Command Line Tools installation prompt if needed):

```sh
cd "$HOME/Downloads"
git clone https://github.com/zhaoyanghenhaoo-bot/personal-ai-memory-engine.git
cd personal-ai-memory-engine
```

ZIP users do not need `git clone`. Type `cd ` (with a trailing space), drag the extracted source folder into Terminal, and press Return. Run `ls` to check for `pyproject.toml` and `README.md`. Run subsequent examples from this source folder.

Reference: [GitHub's official download instructions](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-files-from-github).

## 2. Install PAME and initialize a private store

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pame setup
pame status
```

- `.venv` isolates the Python environment. No `sudo` is required; installation may download build dependencies.
- `pame setup` initializes the default private directory `~/.pame`, the index, settings and bilingual templates. It does not connect Notion, import your chats or start a watcher.
- Before authorizing a journal, `pame status` can show local record counts and report that the listener is not configured. This is expected.

For a custom location, choose a **new empty private directory outside the source repository** before setup:

```sh
export PAME_HOME="$HOME/PAME-private-data"
pame setup
```

Set the same `PAME_HOME` in future shells, or place `--root` before the subcommand (e.g. `pame --root "$HOME/PAME-private-data" status`). Never place the store inside the checkout or commit real data disguised as examples.

In Finder press `Command + Shift + G` and enter `~/.pame` (or your chosen location). The store includes `01-Raw`, `02-Processed`, `03-Memory`, `04-Index`, `05-Reports` and `templates`. Evidence and indexes are stored separately; exact files depend on the route used and appear in the generated reports.

## 3. Save and inspect your first memory

Use the bundled fictional fixtures rather than real chat data:

```sh
pame submit --file examples/capture_fictional_v1.json
pame submit --file examples/capture_fictional_v2.json
pame submit --file examples/capture_fictional_v2.json
pame status
```

The first creates a fictional record, the second illustrates a correction, and the third shows that an identical revision is not duplicated. Inspect the receipts and counts. Fictional inputs are kept separate from real Markdown records. Read the example JSON to see source, role, exact wording, revision and correction evidence. At this point you have a working local store, with no Notion account or AI subscription required.

**Want offline-only use? You can stop here.** To organize past chats, follow [history import](../README.md#import-a-past-chat), first with the demo export, then with selected supported real exports. History is not published automatically. The separate importer does not apply every live-capture exclusion; screen input files yourself first.

## 4. Optional: connect your own Notion

To share memory through capable assistants, use your own Notion workspace. The first release implements provisioning but has not completed a live deployment in a fresh real workspace. Start with a dedicated empty parent rather than existing personal data.

### 4.1 Create a private parent and internal connection

- Create a private blank page in your workspace, for example `PAME Memory`. Do not publish it. Copy its page link.
- Follow [Notion's official internal integration guide](https://www.notion.com/help/create-integrations-with-the-notion-api) to open the developer management UI and create an internal connection/integration in your workspace. Grant necessary read, insert and update content permissions.
- In the parent page's menu, add that connection. Creating a connection does not automatically grant access to the page.
- Store the integration token in a generic password item in macOS Keychain Access: service/item name `PAME.Public.Notion`, account `internal-integration`, password = your token. Use Keychain for the background agent. Do not screenshot, send to an assistant or commit it. If the Keychain UI varies by macOS version, consult its instructions; a trusted password manager can instead provide the `PAME_NOTION_TOKEN` environment variable to the local process.

### 4.2 Obtain the workspace and parent identifiers

The parent link contains a page UUID. PAME accepts a Notion link containing a UUID; use the page's own link, not a complex URL containing other database view identifiers.

The workspace ID is not a page or integration ID. With `.venv` active, the following queries the same Notion API version as the source snapshot. It reads the token locally and outputs only the workspace ID:

```sh
WORKSPACE_ID=$(python - <<'PYTHON'
import json, os, subprocess, urllib.request
token = os.environ.get('PAME_NOTION_TOKEN') or subprocess.check_output(
    ['security', 'find-generic-password', '-s', 'PAME.Public.Notion',
     '-a', 'internal-integration', '-w'], text=True).strip()
request = urllib.request.Request('https://api.notion.com/v1/users/me', headers={
    'Authorization': 'Bearer ' + token, 'Notion-Version': '2026-12-01'})
with urllib.request.urlopen(request, timeout=30) as response:
    print(json.load(response)['bot']['workspace_id'])
PYTHON
)
```

If it fails, inspect the integration type, token, permission and API response rather than guessing an identifier. API versions may change; after an upgrade, follow the current implementation and official API documentation.

Replace the placeholder with your own parent page link and run:

```sh
PARENT_ID='paste your own Notion parent page link'
pame notion --workspace "$WORKSPACE_ID" --parent "$PARENT_ID"
```

Inspect the parent for the Personal Memory Registry, PAME Memory Index and category navigation. The command refreshes local templates with workspace links. If a create response is uncertain, inspect the parent and the private `navigation.json`; do not delete state markers and blindly retry.

### 4.3 Understand the two storage routes

| Route | Storage | Typical use |
| --- | --- | --- |
| Engine-managed | Local Markdown / SQLite and optional Registry publishing | Explicit inputs, versioned records and Codex archiving |
| Assistant direct write | Authorized topic pages in your Notion; optional existing Memories | Proactive capture of durable facts in accessible conversations |

PAME does not provision native Memories. Direct Notion writes are not automatically mirrored locally. Keep a single content master per event, not two independent copies.

## 5. Connect ChatGPT, Dot and V4.0 proactive memory

Follow the [full assistant setup tutorial](assistant-setup.md). The short path is:

1. Run `pame templates` in the activated environment. Find the four English generated files in your private `templates/v4/en` directory (Chinese in `zh-CN`).
2. Create two pages, Agent Operating Guide and Personal Memory Skill, in your Notion. Paste the generated Guide and Skill text. Ordinary pages are not automatically registered native Skills; configure such a feature separately if supported.
3. Copy the real page links and replace these placeholder values:

```sh
GUIDE_PAGE_URL='paste your own Guide link'
SKILL_PAGE_URL='paste your own Skill link'
pame templates --guide-page "$GUIDE_PAGE_URL" --skill-page "$SKILL_PAGE_URL"
```

4. If you agree to ongoing capture of eligible durable content in accessible conversations, run `pame templates --enable-capture` to regenerate instructions containing consent. The command does not modify assistant settings or start a watcher.
5. In a capable ChatGPT custom-instructions or Dot behavior UI, paste the corresponding generated instructions. Authorize the necessary pages using the host's own Notion connection, not by sending an integration token to the assistant.
6. Perform one fictional-fact write, Notion readback and retrieval by a second authorized assistant. Check actual results, without treating a post-check backfill as proactive capture. Verify accessible transcript evidence or confirmed facts separately for voice.

If the host has no Notion write tool, have it produce a structured JSON file in your private directory and follow [explicit submission](../README.md#submit-a-new-decision). Proactive writes are not guaranteed without actual tool access. Mobile and web access also depends on host permissions and capabilities.

## 6. Optional: authorize background capture of one Codex session

No sessions are watched by default. Edit priority people, projects and exclusions in private `policy.json` first. Read the [privacy limitations](../README.md#policy-privacy-and-limits). Current exclusion rules do not guarantee removal from raw journals, staging or the separate history importer.

Select an owned, explicitly approved Codex JSONL journal. Check its compatible format and actual thread ID. Authorization includes **existing and new** records in that journal; do not authorize a journal containing history you do not want captured.

```sh
pame authorize --thread "$THREAD_ID" --journal "$JOURNAL"
pame sync
pame status
```

Set both variables to the actual thread ID and exact journal path before running. Do not scan the entire account. Append `--publish` to `authorize` only after configuring Notion and agreeing to publication. After checking the one-shot result and status, you may install the optional login agent:

```sh
pame install
pame start
pame status
```

If macOS blocks file access, verify the actual Python interpreter and required directories first. Prefer accessible private locations; grant the relevant interpreter system permissions only if needed and understood, never blanket Full Disk Access to all programs. Keep the installation virtual environment in place.

## 7. Daily use, backup, pause and uninstall

| Command | Purpose |
| --- | --- |
| `pame status` | Status and counts |
| `pame recent` / `pame pending` | Recent processing and pending records |
| `pame whitelist list` | Inspect the pinned authorized scope |
| `pame pause` / `pame resume` | Pause or resume the separate local worker |
| `pame stop` | Stop the agent, keeping the archive |
| `pame retry` | Retry after resolving an error, not to overwrite a conflict |
| `pame uninstall` | Remove the agent; data remains |

In a new Terminal, enter the original source directory and run `source .venv/bin/activate`. Restore the same custom `PAME_HOME` if applicable. Back up the full private store to protected storage you control. Local files are not independently encrypted; use disk protection such as FileVault. Never commit the store, generated real-link templates, logs or tokens.

To remove the software, stop and uninstall an installed agent first, then run `python -m pip uninstall personal-ai-memory-engine`. The private archive is not deleted by these commands; manage local and Notion copies separately if removal is desired.

**Troubleshooting:** for `pame: command not found`, check the original virtual environment and installation; for Notion 404/permission errors, check the parent connection; for blocked queues or repeated messages, inspect receipts and scope before changing state. Windows and Linux are not supported installation targets yet.
