#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Antigravity Session & Cache Cleaner
Cross-platform cleanup utility for Google Antigravity, Antigravity IDE, and agy CLI.
Supports Windows, macOS, and Linux with zero third-party dependencies.

Modes:
  1. Online API mode (preferred): Uses Antigravity's built-in ConversationService
     when ANTIGRAVITY_LS_ADDRESS and ANTIGRAVITY_CSRF_TOKEN are present, then
     cleans up any orphaned files across ~/.gemini/antigravity and ~/.gemini/antigravity-ide.
  2. Offline disk mode (fallback): Cleans .db/.pb conversation files, brain/,
     annotations/, agyhub_summaries_proto.pb, conversation_summaries.db, and
     IDE state.vscdb caches directly.
"""

import argparse
import glob
import json
import os
import platform
import re
import shutil
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timedelta

UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
PRESERVED_BRAIN_NAMES = {"tempmediaStorage"}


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
    Parse ISO-8601 / RFC-3339 timestamps safely across Python 3.8+ (including 7-digit
    fractional seconds like '2026-10-30 05:18:40.1250769+00:00').
    """
    t_str = str(raw_time).strip().replace("Z", "+00:00")
    t_str = re.sub(r"(\.\d{6})\d+", r"\1", t_str)
    dt = datetime.fromisoformat(t_str)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=target_tz)
    return dt.astimezone(target_tz)


def extract_cid_from_filename(fname):
    """Extract conversation UUID from a .db / .pb / .pbtxt filename if valid."""
    stem = fname.split(".", 1)[0]
    return stem if UUID_RE.match(stem) else None


def get_path_size(path):
    """Calculate total size in bytes for a file or directory."""
    if not os.path.exists(path):
        return 0
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def call_conversation_service(ls_address, csrf_token, method, payload, timeout=15):
    """Call Antigravity ConversationService over Connect HTTP+JSON using stdlib only."""
    url = f"http://{ls_address}/product.v1.ConversationService/{method}"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf_token,
        },
    )
    # Bypass system HTTP proxies for local language server requests
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def list_sessions_via_api(ls_address, csrf_token):
    """List all interactive conversations (including archived) via ConversationService."""
    sessions = {}
    page_token = ""
    while True:
        payload = {"pageSize": 100, "includeArchived": True}
        if page_token:
            payload["pageToken"] = page_token
        data = call_conversation_service(ls_address, csrf_token, "ListConversations", payload)
        for conv in data.get("conversations", []):
            cid = conv.get("id")
            if not cid:
                continue
            ann = conv.get("annotations") or {}
            state = conv.get("state") or {}
            meta = conv.get("metadata") or {}
            sessions[cid] = {
                "id": cid,
                "title": ann.get("title") or state.get("summary") or "(Untitled)",
                "time": state.get("updateTime") or meta.get("createTime") or "",
            }
        page_token = data.get("nextPageToken") or ""
        if not page_token:
            break
    return sessions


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


def scan_disk_cids(paths):
    """Scan conversations (.db / .pb), brain/, and annotations/ for conversation UUIDs."""
    cids = set()
    for base in [paths["ag"], paths["ag_ide"]]:
        cdir = os.path.join(base, "conversations")
        if os.path.exists(cdir):
            for fname in os.listdir(cdir):
                if fname.endswith(".db") or fname.endswith(".pb"):
                    cid = extract_cid_from_filename(fname)
                    if cid:
                        cids.add(cid)

        bdir = os.path.join(base, "brain")
        if os.path.exists(bdir):
            for name in os.listdir(bdir):
                if name not in PRESERVED_BRAIN_NAMES and UUID_RE.match(name):
                    cids.add(name)

        adir = os.path.join(base, "annotations")
        if os.path.exists(adir):
            for fname in os.listdir(adir):
                cid = extract_cid_from_filename(fname)
                if cid:
                    cids.add(cid)
    return cids


def classify_sessions(all_cids, session_meta, keep_ids, delete_all, cutoff_time, local_tz):
    """Split all_cids into (keep_cids, delete_cids) based on retention policy."""
    keep_cids = set(keep_ids)
    delete_cids = set()

    for cid in all_cids:
        if cid in keep_cids:
            continue
        if delete_all:
            delete_cids.add(cid)
            continue

        info = session_meta.get(cid)
        if info and info.get("time"):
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

    return keep_cids, delete_cids


def remove_physical_files(paths, delete_cids):
    """Remove conversation (.db*, .pb), brain/<id>, and annotations/<id>* files."""
    freed_bytes = 0
    deleted_conv_files = 0
    deleted_brain_dirs = 0
    deleted_annotations = 0

    for base in [paths["ag"], paths["ag_ide"]]:
        cdir = os.path.join(base, "conversations")
        bdir = os.path.join(base, "brain")
        anndir = os.path.join(base, "annotations")

        if os.path.exists(cdir):
            for cid in delete_cids:
                for pattern in (f"{cid}.db*", f"{cid}.pb*"):
                    for p in glob.glob(os.path.join(cdir, pattern)):
                        try:
                            freed_bytes += get_path_size(p)
                            os.remove(p)
                            deleted_conv_files += 1
                        except OSError:
                            pass

        if os.path.exists(bdir):
            for cid in delete_cids:
                bp = os.path.join(bdir, cid)
                if os.path.exists(bp):
                    try:
                        freed_bytes += get_path_size(bp)
                        shutil.rmtree(bp, ignore_errors=True)
                        deleted_brain_dirs += 1
                    except OSError:
                        pass

        if os.path.exists(anndir):
            for cid in delete_cids:
                for ap in glob.glob(os.path.join(anndir, f"{cid}*")):
                    try:
                        freed_bytes += get_path_size(ap)
                        os.remove(ap)
                        deleted_annotations += 1
                    except OSError:
                        pass

    return freed_bytes, deleted_conv_files, deleted_brain_dirs, deleted_annotations


def rewrite_proto_snapshot(pb_path, keep_cids, no_backup):
    """Filter agyhub_summaries_proto.pb so only kept session IDs remain."""
    if not os.path.exists(pb_path):
        return
    if not no_backup:
        backup_file(pb_path)
    try:
        with open(pb_path, "rb") as f:
            raw_pb = f.read()
        keep_bytes = {s.encode("utf-8") for s in keep_cids}
        clean_pb = filter_proto_bytes(raw_pb, keep_bytes)
        with open(pb_path, "wb") as f:
            f.write(clean_pb)
    except Exception as err:
        print(f"[Warn] Proto snapshot update skipped ({pb_path}): {err}")


def clean_offline_indexes(paths, keep_cids, no_backup):
    """Clean proto snapshots, SQLite summary index, and IDE state.vscdb cache."""
    for base in [paths["ag"], paths["ag_ide"]]:
        rewrite_proto_snapshot(os.path.join(base, "agyhub_summaries_proto.pb"), keep_cids, no_backup)

    summary_db = os.path.join(paths["ag"], "conversation_summaries.db")
    if os.path.exists(summary_db):
        if not no_backup:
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


def run_online_cleanup(args, paths, ls_address, csrf_token, base_keep_ids, cutoff_time, local_tz):
    """Primary cleanup path using Antigravity's official ConversationService API."""
    api_sessions = list_sessions_via_api(ls_address, csrf_token)
    disk_cids = scan_disk_cids(paths)
    all_cids = set(api_sessions.keys()) | disk_cids

    keep_cids, delete_cids = classify_sessions(
        all_cids, api_sessions, base_keep_ids, args.all, cutoff_time, local_tz
    )
    api_delete_cids = delete_cids & set(api_sessions.keys())
    orphan_delete_cids = delete_cids - api_delete_cids

    print("=== Antigravity Session Cleanup Report ===")
    print(f"Platform               : {platform.system()}")
    print("Mode                   : Online API (ConversationService) + Orphan Disk Sweep")
    print(f"Total sessions detected: {len(all_cids)} (API: {len(api_sessions)}, Orphan disk: {len(disk_cids - set(api_sessions.keys()))})")
    print(f"Sessions to keep       : {len(keep_cids)}")
    print(f"Sessions to delete     : {len(delete_cids)} (API: {len(api_delete_cids)}, Orphan disk: {len(orphan_delete_cids)})")

    if keep_cids:
        print("\n[Sample sessions to keep]")
        for cid in list(keep_cids)[:5]:
            title = api_sessions.get(cid, {}).get("title", "(Untitled)")
            print(f"  - {cid[:8]}... : {title}")

    if args.dry_run:
        print("\n[Dry Run] No sessions or files were modified.")
        return

    api_deleted = 0
    api_failed = 0
    for cid in api_delete_cids:
        try:
            call_conversation_service(
                ls_address, csrf_token, "DeleteConversation", {"conversationId": cid}
            )
            api_deleted += 1
        except Exception as err:
            print(f"[Warn] API delete failed for {cid}: {err}")
            api_failed += 1

    # Sweep any remaining disk files (e.g. antigravity-ide legacy .pb files, orphaned brain/annotations)
    freed_bytes, deleted_conv_files, deleted_brain_dirs, deleted_annotations = remove_physical_files(
        paths, delete_cids
    )
    rewrite_proto_snapshot(
        os.path.join(paths["ag_ide"], "agyhub_summaries_proto.pb"), keep_cids, args.no_backup
    )

    print("\n[Cleanup Complete]")
    print(f"API conversations deleted     : {api_deleted} (failed: {api_failed})")
    print(f"Leftover conv files removed   : {deleted_conv_files}")
    print(f"Leftover brain dirs removed   : {deleted_brain_dirs}")
    print(f"Leftover annotations removed  : {deleted_annotations}")
    print(f"Extra orphan space freed      : {freed_bytes / (1024 * 1024):.2f} MB")


def run_offline_cleanup(args, paths, base_keep_ids, cutoff_time, local_tz):
    """Fallback cleanup path when ConversationService is unavailable."""
    summary_db = os.path.join(paths["ag"], "conversation_summaries.db")
    db_sessions = get_session_info_from_db(summary_db)
    all_cids = set(db_sessions.keys()) | scan_disk_cids(paths)

    keep_cids, delete_cids = classify_sessions(
        all_cids, db_sessions, base_keep_ids, args.all, cutoff_time, local_tz
    )

    print("=== Antigravity Session Cleanup Report ===")
    print(f"Platform               : {platform.system()}")
    print("Mode                   : Offline Disk Cleanup (Fallback)")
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

    freed_bytes, deleted_conv_files, deleted_brain_dirs, deleted_annotations = remove_physical_files(
        paths, delete_cids
    )
    clean_offline_indexes(paths, keep_cids, args.no_backup)

    print("\n[Cleanup Complete]")
    print(f"Deleted conversation files    : {deleted_conv_files}")
    print(f"Deleted brain artifact dirs   : {deleted_brain_dirs}")
    print(f"Deleted annotation files      : {deleted_annotations}")
    print(f"Disk space freed              : {freed_bytes / (1024 * 1024):.2f} MB")
    print(
        "Tip: If Antigravity was running during offline cleanup, run 'Developer: Reload Window' (Ctrl+Shift+P)."
    )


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
        help="Remove all historical sessions (except protected IDs)",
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
        help="Preview sessions to keep/delete without modifying any sessions or files",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Skip creating .bak backups for summary DB and protobuf snapshots",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip ConversationService API and run offline disk cleanup directly",
    )
    args = parser.parse_args()

    paths = get_storage_paths()
    local_now = datetime.now().astimezone()
    local_tz = local_now.tzinfo
    cutoff_time = (local_now - timedelta(days=args.days)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    base_keep_ids = set(args.keep_ids)
    current_cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    if current_cid:
        base_keep_ids.add(current_cid)

    ls_address = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf_token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()

    if not args.offline and ls_address and csrf_token:
        try:
            run_online_cleanup(
                args, paths, ls_address, csrf_token, base_keep_ids, cutoff_time, local_tz
            )
            return
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as err:
            print(f"[Warn] ConversationService unavailable ({err}), falling back to offline mode.\n")

    run_offline_cleanup(args, paths, base_keep_ids, cutoff_time, local_tz)


if __name__ == "__main__":
    main()
