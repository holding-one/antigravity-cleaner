---
name: antigravity-cleaner
description: >-
  Clean historical conversations, brain artifacts, protobuf snapshots, and IDE sidebar caches
  for Google Antigravity, Antigravity IDE, and agy CLI. Trigger when the user wants to clean up
  old chats, free disk space, or fix ghost sessions that reappear or fail to open after deletion.
---

# Antigravity Cleaner

Safe, dual-mode cleanup utility for Google Antigravity, Antigravity IDE, and `agy` CLI.

## When to Use
- Too many historical conversations causing sidebar clutter or slow loading.
- Large disk usage inside `~/.gemini/antigravity/brain/` or `~/.gemini/antigravity-ide/brain/`.
- Ghost sessions or legacy `.pb` conversations that fail to open or reappear after restarting the IDE.

## Dual-Mode Cleanup Architecture
1. **Online API Mode (Preferred)**: When `ANTIGRAVITY_LS_ADDRESS` and `ANTIGRAVITY_CSRF_TOKEN` are present (inside an Antigravity agent session), lists all conversations (including archived) via `ConversationService/ListConversations` and deletes targets cleanly via `ConversationService/DeleteConversation`, then sweeps any remaining orphaned `.pb`/`.db*`, `brain/<id>/`, `annotations/`, and `antigravity-ide/agyhub_summaries_proto.pb` files.
2. **Offline Disk Mode (Fallback)**: When running outside Antigravity (or with `--offline`), cleans:
   - **Physical Layer**: `conversations/<id>.db*`, `conversations/<id>.pb*`, `brain/<id>/`, and `annotations/<id>*` across both `~/.gemini/antigravity` and `~/.gemini/antigravity-ide`.
   - **Snapshot Layer**: Rewrites `agyhub_summaries_proto.pb` in both directories to retain only kept session IDs.
   - **Index & UI Cache Layer**: Cleans `conversation_summaries.db` (plus FTS index and `VACUUM`) and removes stale `trajectorySummaries` entries in `state.vscdb`.

## Usage

Locate `scripts/clean_sessions.py` relative to this skill directory and run with Python 3:

| Command | Description |
| :--- | :--- |
| `python scripts/clean_sessions.py --dry-run` | Preview kept and deleted sessions without modifying files |
| `python scripts/clean_sessions.py` | Keep only today's sessions and clean all older ones |
| `python scripts/clean_sessions.py --days 3` | Keep sessions from the last 3 days |
| `python scripts/clean_sessions.py --days 7` | Keep sessions from the last 7 days |
| `python scripts/clean_sessions.py --all` | Delete all historical sessions |
| `python scripts/clean_sessions.py --keep-ids <id1> <id2>` | Protect specific session UUIDs |
| `python scripts/clean_sessions.py --offline` | Force offline disk cleanup instead of `ConversationService` |

## Safety Checklist
- Always run `--dry-run` first when the user has not explicitly confirmed a retention window.
- When invoked from an active Antigravity conversation, `ANTIGRAVITY_CONVERSATION_ID` is automatically protected (you may still pass extra UUIDs via `--keep-ids`).
- In offline mode, advise the user to close Antigravity Desktop / IDE first or execute `Developer: Reload Window` (`Ctrl+Shift+P`) after cleanup.
