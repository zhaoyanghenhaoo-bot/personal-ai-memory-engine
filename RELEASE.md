# PAME v1.0.0 | First macOS release

[简体中文](RELEASE.zh-CN.md) · [Home](README.md) · [Beginner setup](docs/getting-started.md)

**Your memory. Your data. Any AI.**

PAME organizes durable AI conversations, project decisions and corrections into an archive the user controls. The first release includes a local engine, optional Notion integration and V4.0 guidelines for capable, authorized assistants.

## What's included

- Local Markdown source archives and SQLite indexes, revisions, deduplication and evidence-linked corrections.
- Offline import of supported chat exports with available nodes and branches.
- Structured submission, optional Notion Registry publishing, category navigation and incremental processing.
- Single-session macOS Codex journal capture, whitelist and optional login agent; off by default.
- Explicit Claude Code session/hook staging adapter and structured submission for other assistants.
- Bilingual V4.0 Guide, Skill, ChatGPT instructions and Dot instructions; `pame templates` generates user-specific links and optional ongoing consent text.
- Bilingual README, beginner setup, Notion configuration and assistant integration tutorials.

## Compatibility and known limitations

macOS is the supported local runtime. The package declares Python 3.9 as its minimum; Python 3.12 is recommended and used in CI. Windows is unsupported and Linux is unvalidated. Mobile, tablet and browser users may access Notion memory through capable authorized hosts; the engine does not run on those devices.

Live provisioning in a fresh real Notion workspace remains unvalidated. Proactive conversation-level capture depends on host tools and user consent. Direct assistant writes to Notion are not automatically mirrored locally. No complete voice collector or bundled OCR is included. Exclusion and credential-detection rules have limitations, and local files are not independently encrypted. See the README privacy section.

Local use needs no cloud account or AI subscription. Building/installing may require network access. Keep real data and configuration outside the source repository, and use a separate environment for any existing personal deployment.

## Get started

Download or clone the final reviewed v1.0.0 tag, follow the [setup guide](docs/getting-started.md), run `pame setup` and try the fictional examples. Choose local-only use, Notion sharing or pinned Codex capture when ready.

MIT; see [LICENSE](LICENSE) and [NOTICE](NOTICE.md). Redacted feedback is welcome.
