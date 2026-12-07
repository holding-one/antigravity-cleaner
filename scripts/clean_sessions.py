#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Antigravity Session & Cache Cleaner
Cross-platform cleanup utility for Google Antigravity, Antigravity IDE, and agy CLI.
Supports Windows, macOS, and Linux with zero third-party dependencies.
"""

import argparse
import glob
import os
import platform
import re
import shutil
import sqlite3
from datetime import datetime, timedelta


def get_storage_paths():
    """Detect Antigravity data and IDE/VS Code state paths across Windows, macOS, and Linux."""
    home = os.path.expanduser("~")
    system = platform.system()

    if system == "Windows":
        base_cfg = os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))
    elif system == "Darwin":
        base_cfg = os.path.join(home, "Library", "Application Support")
    else:
        base_cfg = os.path.join(home, ".config")

    # Cover Antigravity IDE, Antigravity Desktop, and VS Code extension host
    vscdb_candidates = []
    for app_name in ["Antigravity IDE", "Antigravity", "Code"]:
        user_dir = os.path.join(base_cfg, app_name, "User")
        main_vdb = os.path.join(user_dir, "globalStorage", "state.vscdb")
        if os.path.exists(main_vdb):
            vscdb_candidates.append(main_vdb)
        vscdb_candidates.extend(
            glob.glob(os.path.join(user_dir, "profiles", "*", "globalStorage", "state.vscdb"))
        )

    return {
        "ag": os.path.join(home, ".gemini", "antigravity"),
        "ag_ide": os.path.join(home, ".gemini", "antigravity-ide"),
        "vscdbs": vscdb_candidates,
    }


def parse_iso_datetime(raw_time, target_tz):
    """
    Parse ISO-8601 timestamps safely across Python 3.8+ (including 7-digit fractional seconds
    like '2026-10-30 05:18:40.1250769+00:00' which breaks Python <= 3.10 fromisoformat).
    """
    t_str = str(raw_time).strip().replace("Z", "+00:00")
    # Truncate fractional seconds longer than 6 digits to microseconds
    t_str = re.sub(r"(\.\d{6})\d+", r"\1", t_str)
    dt = datetime.fromisoformat(t_str)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=target_tz)
    return dt.astimezone(target_tz)


def read_varint(buf, pos):
    """Decode a protobuf varint starting at pos."""
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return result, pos


def filter_proto_bytes(data, keep_ids_bytes):
    """Filter top-level length-delimited entries in agyhub_summaries_proto.pb."""
    pos = 0
    kept_chunks = []
    while pos < len(data):
        start_pos = pos
        try:
            tag, pos = read_varint(data, pos)
            wire_type = tag & 0x07
            if wire_type == 2:
                length, pos = read_varint(data, pos)
                val = data[pos : pos + length]
                pos += length
                if any(kid in val for kid in keep_ids_bytes):
                    kept_chunks.append(data[start_pos:pos])
            elif wire_type == 0:
                _, pos = read_varint(data, pos)
            else:
                break
        except Exception:
            break
    return b"".join(kept_chunks)


def get_session_info_from_db(db_path):
    """Read conversation summary metadata from SQLite index."""
    if not os.path.exists(db_path):
        return {}
    results = {}
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute(
            "SELECT conversation_id, title, preview, last_modified_time FROM conversation_summaries"
        )
        for cid, title, preview, mtime in cur.fetchall():
            results[cid] = {
                "id": cid,
                "title": title or preview or "(Untitled)",
                "time": str(mtime),
            }
        conn.close()
    except Exception:
        pass
    return results


def backup_file(path):
    """Create a .bak backup next to a critical metadata file before modifying it."""
    if os.path.exists(path):
        try:
            shutil.copy2(path, f"{path}.bak")
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(
        description="Antigravity Session & Cache Cleaner (Windows / macOS / Linux)"
    )
    parser.add_argument(
        "--days",
        type=int,
        default=0,
        help="Keep sessions modified within the last N days (default: 0, keep today only)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Remove all historical sessions (except IDs listed in --keep-ids)",
    )
    parser.add_argument(
        "--keep-ids",
        nargs="*",
        default=[],
        help="Explicitly protect specific conversation UUIDs from deletion",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview sessions to keep/delete without modifying any files",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Skip creating .bak backups for summary DB and protobuf snapshot",
    )
    args = parser.parse_args()

    paths = get_storage_paths()
    local_now = datetime.now().astimezone()
    local_tz = local_now.tzinfo
    cutoff_time = (local_now - timedelta(days=args.days)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    summary_db = os.path.join(paths["ag"], "conversation_summaries.db")
    db_sessions = get_session_info_from_db(summary_db)

    all_cids = set(db_sessions.keys())
    for base in [paths["ag"], paths["ag_ide"]]:
        cdir = os.path.join(base, "conversations")
        if os.path.exists(cdir):
            for fname in os.listdir(cdir):
                if fname.endswith(".db"):
                    all_cids.add(fname[:-3])

    keep_cids = set(args.keep_ids)
    delete_cids = set()

    for cid in all_cids:
        if cid in keep_cids:
            continue
        if args.all:
            delete_cids.add(cid)
            continue

        info = db_sessions.get(cid)
        if info:
            try:
                dt = parse_iso_datetime(info["time"], local_tz)
                if dt < cutoff_time:
                    delete_cids.add(cid)
                else:
                    keep_cids.add(cid)
            except Exception:
                # Fail-safe: keep session if timestamp format cannot be parsed
                keep_cids.add(cid)
        else:
            # Orphan physical file without any summary record
            delete_cids.add(cid)

    print("=== Antigravity Session Cleanup Report ===")
    print(f"Platform               : {platform.system()}")
    print(f"Total sessions detected: {len(all_cids)}")
    print(f"Sessions to keep       : {len(keep_cids)}")
    print(f"Sessions to delete     : {len(delete_cids)}")

    if keep_cids:
        print("\n[Sample sessions to keep]")
        for cid in list(keep_cids)[:5]:
            title = db_sessions.get(cid, {}).get("title", "(Untitled)")
            print(f"  - {cid[:8]}... : {title}")

    if args.dry_run:
        print("\n[Dry Run] No files were modified.")
        return

    freed_bytes = 0
    deleted_db_files = 0
    deleted_brain_dirs = 0

    # 1. Remove physical files (.db*, brain/<uuid>, annotations)
    for base in [paths["ag"], paths["ag_ide"]]:
        cdir = os.path.join(base, "conversations")
        bdir = os.path.join(base, "brain")
        anndir = os.path.join(base, "annotations")

        if os.path.exists(cdir):
            for cid in delete_cids:
                for p in glob.glob(os.path.join(cdir, f"{cid}.db*")):
                    try:
                        freed_bytes += os.path.getsize(p)
                        os.remove(p)
                        deleted_db_files += 1
                    except Exception:
                        pass

        if os.path.exists(bdir):
            for cid in delete_cids:
                bp = os.path.join(bdir, cid)
                if os.path.exists(bp):
                    try:
                        for root, _, files in os.walk(bp):
                            for f in files:
                                try:
                                    freed_bytes += os.path.getsize(os.path.join(root, f))
                                except Exception:
                                    pass
                        shutil.rmtree(bp, ignore_errors=True)
                        deleted_brain_dirs += 1
                    except Exception:
                        pass

        if os.path.exists(anndir):
            for cid in delete_cids:
                for ap in glob.glob(os.path.join(anndir, f"{cid}*")):
                    try:
                        os.remove(ap)
                    except Exception:
                        pass

    # 2. Rewrite agyhub_summaries_proto.pb snapshot to prevent ghost sessions returning
    pb_path = os.path.join(paths["ag"], "agyhub_summaries_proto.pb")
    if os.path.exists(pb_path):
        if not args.no_backup:
            backup_file(pb_path)
        try:
            with open(pb_path, "rb") as f:
                raw_pb = f.read()
            keep_bytes = {s.encode("utf-8") for s in keep_cids}
            clean_pb = filter_proto_bytes(raw_pb, keep_bytes)
            with open(pb_path, "wb") as f:
                f.write(clean_pb)
        except Exception as err:
            print(f"[Warn] Proto snapshot update skipped: {err}")

    # 3. Clean SQLite summary index (each table handled independently for schema compatibility)
    if os.path.exists(summary_db):
        if not args.no_backup:
            backup_file(summary_db)
        try:
            conn = sqlite3.connect(summary_db)
            cur = conn.cursor()
            for table in ["conversation_summaries", "conversations_fts", "conversation_parents"]:
                try:
                    if keep_cids:
                        placeholders = ",".join("?" for _ in keep_cids)
                        cur.execute(
                            f"DELETE FROM {table} WHERE conversation_id NOT IN ({placeholders})",
                            list(keep_cids),
                        )
                    else:
                        cur.execute(f"DELETE FROM {table}")
                except Exception:
                    pass
            conn.commit()
            cur.execute("VACUUM")
            conn.close()
        except Exception as err:
            print(f"[Warn] SQLite summary DB update note: {err}")

    # 4. Clear IDE/VS Code frontend trajectory summary cache (preserve sidebar workspaces)
    for vdb in paths["vscdbs"]:
        if os.path.exists(vdb):
            try:
                conn = sqlite3.connect(vdb)
                cur = conn.cursor()
                cur.execute(
                    "DELETE FROM ItemTable WHERE key = 'antigravityUnifiedStateSync.trajectorySummaries'"
                )
                conn.commit()
                cur.execute("VACUUM")
                conn.close()
            except Exception:
                pass

    print("\n[Cleanup Complete]")
    print(f"Deleted conversation DB files : {deleted_db_files}")
    print(f"Deleted brain artifact dirs   : {deleted_brain_dirs}")
    print(f"Disk space freed              : {freed_bytes / (1024 * 1024):.2f} MB")
    print(
        "Tip: If the sidebar still shows stale entries, run 'Developer: Reload Window' (Ctrl+Shift+P)."
    )


if __name__ == "__main__":
    main()
