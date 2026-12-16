# Connect ChatGPT and Dot to PAME V4.0

[中文教程](assistant-setup.zh-CN.md) · [Home](../README.md) · [Beginner install and Notion setup](getting-started.md)

This is an assistant-level workflow, not an account-wide collector. It uses your own authorized Notion connection and pages, or explicit PAME submission. Installation alone cannot grant connector access or enable proactive capture.

## 1. Initialize the store

Follow the [beginner guide](getting-started.md) to install, then run `pame setup`. For an existing store, use the same `PAME_HOME` / `--root`. Run `pame templates` to regenerate bilingual files in `templates/v4/en` and `templates/v4/zh-CN` inside your private data directory. The eight generated Markdown files are a Guide, Skill, ChatGPT Instructions and Dot Instructions in each language. Copy generated files elsewhere in your private data directory before customizing; refresh replaces generated outputs only. Do not commit them after real IDs have been inserted. Original templates live in `memory_engine/template_assets/`.

## 2. Configure Notion and choose your routes

Follow the [Notion setup guide](getting-started.md#4-optional-connect-your-own-notion) to create your own dedicated parent page, internal integration and credentials. `pame notion --workspace "$WORKSPACE_ID" --parent "$PARENT_ID"` creates the Registry and index/category navigation and refreshes templates with those links. A real new-workspace setup has not yet been validated in this release. Do not assume a successful local install proves cloud access.

For direct assistant writes, use a separate topic record under the authorized index or category page. Native Memories, if available and designated by you, can store concise facts; it is not created by PAME. For engine-managed records use structured submission and optional Registry publishing. Do not manually write engine-managed Registry rows or create a duplicate master. Direct Notion writes remain cloud-only unless explicitly transferred and verified; the engine does not automatically mirror arbitrary new topic pages.

In your own workspace, make two ordinary pages named Agent Operating Guide and Personal Memory Skill. Paste the corresponding generated Guide and Skill Markdown into them. You may ask an authorized Notion-connected assistant to create them from the generated text, but verify the destination. A page is not automatically a registered Notion Skill; if your host supports actual skills, configure it separately or use the page as an instruction reference. Do not share your integration token with the assistant. Give the assistant only the necessary page access using its own supported connection.

Copy the two page links, replace the placeholder values below, and generate the bootstrap with real links:

```sh
GUIDE_PAGE_URL='paste your own Guide link'
SKILL_PAGE_URL='paste your own Skill link'
pame templates --guide-page "$GUIDE_PAGE_URL" --skill-page "$SKILL_PAGE_URL"
```

The command records your chosen page IDs locally; it does not create or remotely verify those two pages. Confirm that both are in your selected workspace. Re-copy the generated Guide/Skill if you want their self-references refreshed. To generate instructions containing your explicit ongoing consent, run `pame templates --enable-capture` after the links are set (or combine the flags). Only paste the enabled instructions if you agree to the scope. Running this command alone changes no assistant setting or backend watcher.

## 3. ChatGPT

Open Settings → Personalization → Custom Instructions (UI labels vary). Paste the generated ChatGPT Instructions, retaining unrelated personal preferences if possible. If there is a character limit, keep the real Guide and Skill links, the consent sentence and the tool/authorization boundaries; ask the assistant to read the full pages. Configure a Notion connection if available. In a new conversation ask it to read the guide and skill and identify the configured index. Do not treat a verbal claim as a tool result.

## 4. Dot

If Dot is available to your account, open its behavior/customization settings and paste the generated Dot Instructions. Use its supported Notion connection if available; verify that it can read the same guide and write to the authorized destination. The availability of text, voice, transcripts and tool use depends on the host. During a call it may save confirmed accessible facts if supported; after a call it may process a real accessible transcript if triggered. Neither continuous recording nor a guaranteed post-call callback is implemented by PAME.

## 5. A single practical acceptance check

With ongoing consent enabled, mention a harmless durable test fact explicitly labeled fictional (e.g., “Fictional PAME test: the example project uses blue labels”). Ask the assistant to report whether it already saved the fact, **without backfilling** during the check. Inspect the link in Notion and use a separate authorized assistant to retrieve it. Keep fictional records clearly separate from real memory. To check voice, use a separate harmless spoken test fact and repeat the readback; verify whether actual transcript evidence exists. If no write happened, explicit submission is the supported fallback, not proof of continuous capture. No need to repeat this test routinely.

## 6. Explicit fallback

Ask the assistant for a private protocol 0.4 JSON record using the Skill and the repository examples. Save it outside the checkout. Run `pame submit --file record.json` for a real-data preview; add `--archive-real` to save locally and `--publish` to publish if configured and approved. Keep a single authoritative record. Do not submit the same directly saved Notion fact as a new independent master. There is no automatic tool bridge from every ChatGPT/Dot host to your terminal.

To revoke ongoing authorization, replace the enabled instructions with the default generated version and instruct the assistant to stop saving; remove/restrict its Notion connection as desired. This does not delete already saved records or affect the separate Codex watcher. Use `pame pause` or `pame stop` for an explicitly authorized local watcher.
