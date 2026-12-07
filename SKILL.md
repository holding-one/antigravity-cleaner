---
name: antigravity-cleaner
description: >-
  Clean historical conversations, brain artifacts, protobuf snapshots, and IDE sidebar caches
  for Google Antigravity, Antigravity IDE, and agy CLI. Trigger when the user wants to clean up
  old chats, free disk space, or fix ghost sessions that reappear or fail to open after deletion.
---

# Antigravity Cleaner

Safe, three-layer cleanup utility for Google Antigravity, Antigravity IDE, and `agy` CLI.

## When to Use
- Too many historical conversations causing sidebar clutter or slow loading.
- Large disk usage inside `~/.gemini/antigravity/brain/` or `~/.gemini/antigravity-ide/brain/`.
- Ghost sessions that fail to open or reappear after restarting the IDE.

## Three-Layer Cleanup Architecture
1. **Physical Layer**: Removes `conversations/<id>.db*`, `brain/<id>/`, and `annotations/<id>*` across both `~/.gemini/antigravity` and `~/.gemini/antigravity-ide`.
2. **Snapshot Layer**: Parses and rewrites `agyhub_summaries_proto.pb` to retain only kept session IDs, preventing background hub processes from resurrecting deleted entries.
3. **Index & UI Cache Layer**: Cleans `conversation_summaries.db` (plus FTS index and `VACUUM`) and removes stale `trajectorySummaries` entries in `state.vscdb`.

## Usage

Locate `scripts/clean_sessions.py` relative to this skill directory and run with Python 3:

| Command | Description |
| :--- | :--- |
| `python scripts/clean_sessions.py --dry-run` | Preview kept and deleted sessions without modifying files |
| `python scripts/clean_sessions.py` | Keep only today's sessions and clean all older ones |
| `python scripts/clean_sessions.py --days 3` | Keep sessions from the last 3 days |
| `python scripts/clean_sessions.py --days 7` | Keep sessions from the last 7 days |
| `python scripts/clean_sessions.py --all` | Delete all historical sessions |
| `python scripts/clean_sessions.py --keep-ids <id1> <id2>` | Protect specific session UUIDs (always include the current session ID when invoked by an agent) |

## Safety Checklist
- Always run `--dry-run` first when the user has not explicitly confirmed a retention window.
- When invoked from an active Antigravity conversation, pass the current conversation ID via `--keep-ids` so the active session is preserved.
- For a full wipe without background flush interference, advise the user to close Antigravity Desktop / IDE first or execute `Developer: Reload Window` (`Ctrl+Shift+P`) after cleanup.
