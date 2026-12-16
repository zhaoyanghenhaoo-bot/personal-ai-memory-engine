# Personal Memory Skill | V4.0

Use this workflow only for relevant recall, capture or correction. Load the operating guide and obey the user's current authorization.

{{DESTINATIONS}}

## Recall
1. Identify topic, entity, aliases, date and relevant decisions. Search the authorized short facts/index; read the narrow topic; expand to the evidence only if needed. Cite retrieved links and distinguish uncertainty. No unrelated reads or writes in read-only mode.

## Capture / Correct
1. Determine whether the content has durable value and is in the active authorized scope. With ongoing consent, act in the current turn rather than request repeat approval. Skip routine information and explicit exclusions; do not persist credentials. Ask about highly sensitive unclear scope. Select priority P0/P1/P2 and an existing category. Never infer identity from an alias alone.
2. Preserve approved exact user text with speaker, source and available time/branch; keep relevant visible AI wording at P0, important AI evidence at P1, labeled extracts at P2. Mark incomplete speech transcription, image OCR or metadata. Do not retain raw images; use reviewed text or evidence-linked visible AI extraction. Never save hidden reasoning or fabricate text. Corrections need the user's actual statement and the affected prior fact; separate analysis and speculation.
3. Search the destination for the same source or topic/date/text. Use one master. Update current facts and append permitted source evidence; do not duplicate or overwrite conflicts. Record provenance and confirmation. If the user asks to forget, honor the request within authorized tools; explain inaccessible copies rather than retaining a correction history of excluded content.
4. Choose the configured route: direct Notion topic page (or designated existing native Memories), or PAME structured submission. No ad hoc writes to engine-managed Registry rows. If no write tool, prepare an explicit input or draft. Verify the actual write/readback once, report its link or receipt, and distinguish local vs cloud status. Stop on failure or uncertain receipt; reconcile before retry.

## Direct Notion record shape
- Title / topic, category and P0/P1/P2, source link or available source identifier, occurrence time and save time, current fact / decision.
- Exact approved user text, ordered speaker labels; relevant AI reply or clearly labeled summary; image/voice evidence and gaps.
- Confirmed facts vs reports vs analysis, prior fact and correction evidence, related links; cloud-only until local sync actually verified.

## Engine structured input (0.4)
Use the actual schema and examples in the PAME checkout. Required: schema_version `0.4`, stable input_id, positive revision, fictional boolean, title, source.platform, source.conversation_id, messages with unique id, role, exact text, time (or null), and supplied parents. Use exact category keys from the guide. Use stable explicitly assigned local identifiers if host IDs are absent and label their origin; never invent provider IDs. Optional claims require evidence.message_id and exact evidence.quote; confirmed_fact/correction require user confirmation and exact value in user quote; correction needs supersedes. Reviewed images need valid parent and evidence; no raw assets. See `examples/capture_fictional_v1.json`, `examples/capture_fictional_v2.json` and `memory_engine/capture_protocol.py`. The actual parser is authoritative.

`pame submit --file record.json` previews real data; `--archive-real` stores locally; adding `--publish` publishes to configured Registry. Use only with authorization. An AI host without shell/MCP transport cannot execute these commands. A receipt is not evidence that unprovided messages or other platforms were archived.

## Test mode
Keep explicitly fictional verification records outside real topic archives, label them fictional and never convert them into personal facts. A read-only verification request must not trigger backfilling.
