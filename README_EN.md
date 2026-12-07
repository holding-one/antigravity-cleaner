# Antigravity Cleaner

[中文文档](./README.md)

A zero-dependency Python 3 utility and **Antigravity Skill** for deeply cleaning historical conversations, `brain/` artifacts, protobuf snapshots, and IDE sidebar caches across **Google Antigravity**, **Antigravity IDE**, and **agy CLI** on **Windows, macOS, and Linux**.

---

## Why This Tool?

Heavy Antigravity users commonly run into three issues:
1. **Disk Bloat**: `~/.gemini/antigravity/brain/` accumulates gigabytes of logs, screenshots, and intermediate artifacts over time.
2. **Ghost Sessions Reappearing**: Simply deleting `.db` files leaves behind entries in `agyhub_summaries_proto.pb` and the IDE frontend cache (`state.vscdb`), causing deleted chats to reappear on restart and fail to open.
3. **Split Storage Directories**: Both `~/.gemini/antigravity` and `~/.gemini/antigravity-ide` can hold orphaned session files.

`antigravity-cleaner` cleans all three layers in one pass:
- **Physical Layer**: Deletes `conversations/<id>.db*`, `brain/<id>/`, and `annotations/<id>*` across both storage roots.
- **Snapshot Layer**: Parses and rewrites `agyhub_summaries_proto.pb` so only kept session IDs remain.
- **Index & UI Layer**: Purges `conversation_summaries.db` (with `VACUUM`) and clears stale sidebar caches in `state.vscdb`.
- **Safe by Default**: Supports `--dry-run` preview and automatically creates `.bak` backups before modifying metadata files.

---

## Option 1: Run as a Standalone CLI Script

No external packages required (Python 3 standard library only).

```bash
git clone https://github.com/holding-one/antigravity-cleaner.git
cd antigravity-cleaner

# 1. Dry run preview (recommended first)
python scripts/clean_sessions.py --dry-run

# 2. Keep today's sessions only
python scripts/clean_sessions.py

# 3. Keep the last 3 or 7 days
python scripts/clean_sessions.py --days 3
python scripts/clean_sessions.py --days 7

# 4. Protect specific session UUIDs
python scripts/clean_sessions.py --days 3 --keep-ids <uuid-1> <uuid-2>

# 5. Clear all historical sessions
python scripts/clean_sessions.py --all
```

> **Tip**: Close Antigravity Desktop / IDE before a full wipe so background hub processes do not flush in-memory caches back to disk on exit. If the sidebar still shows stale items, run `Developer: Reload Window` (`Ctrl+Shift+P`).

---

## Option 2: Install as an Antigravity Global Skill

Clone directly into your Antigravity global skills directory so you can trigger cleanup via natural language inside any chat.

### Windows (PowerShell)
```powershell
git clone https://github.com/holding-one/antigravity-cleaner.git "$env:USERPROFILE\.gemini\config\skills\antigravity-cleaner"
```

### macOS / Linux
```bash
git clone https://github.com/holding-one/antigravity-cleaner.git ~/.gemini/config/skills/antigravity-cleaner
```

Then start a new conversation and simply ask:
- *"Preview how many old Antigravity sessions can be cleaned."*
- *"Clean Antigravity sessions older than 7 days and free up disk space."*

---

## CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--dry-run` | `False` | Preview sessions to keep/delete without changing any files |
| `--days N` | `0` | Keep sessions from the last `N` days (`0` = today only) |
| `--all` | `False` | Delete all historical sessions except `--keep-ids` |
| `--keep-ids ...` | `[]` | Explicitly protect one or more conversation UUIDs |
| `--no-backup` | `False` | Skip `.bak` backups before modifying metadata files |

## License

MIT
