#!/usr/bin/env python3
"""掃描 data/ 底下所有 .csv.gz，產出 data/manifest.json 供手機雲端快速檢索最新日期與檔案清單。"""
import gzip
import json
import os
from datetime import datetime, timedelta, timezone

TW_TZ = timezone(timedelta(hours=8))
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")


def inspect_gz(path):
    first_ts = last_ts = None
    count = 0
    with gzip.open(path, "rt", encoding="utf-8-sig", errors="replace") as f:
        header = f.readline()
        for line in f:
            line = line.strip()
            if not line:
                continue
            ts = line.split(",", 1)[0]
            if first_ts is None:
                first_ts = ts
            last_ts = ts
            count += 1
    return count, first_ts, last_ts


def main():
    files = {}
    for dirpath, _, filenames in os.walk(DATA_DIR):
        for fn in sorted(filenames):
            if not fn.endswith(".csv.gz"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, ROOT_DIR).replace("\\", "/")
            cnt, t0, t1 = inspect_gz(full)
            files[rel] = {
                "rows": cnt,
                "first": t0,
                "last": t1,
                "bytes": os.path.getsize(full),
            }
    manifest = {
        "updated_at": datetime.now(TW_TZ).isoformat(timespec="seconds"),
        "count": len(files),
        "files": dict(sorted(files.items())),
    }
    out = os.path.join(DATA_DIR, "manifest.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"Manifest written: {len(files)} files")


if __name__ == "__main__":
    main()
