#!/usr/bin/env python3
"""Download TDLR electrician license subsets from data.texas.gov (Socrata).

Writes data/raw/tdlr_{EC,JE,ME}_*.json (paged, 50k per page). Idempotent:
existing complete pages are skipped; a final partial page is overwritten.
"""
import json, sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/raw"
RAW.mkdir(parents=True, exist_ok=True)
BASE = "https://data.texas.gov/resource/7358-krk7.json"
SUBTYPES = ["EC", "JE", "ME"]
PAGE = 50000
FRESH_HOURS = 20   # re-fetch anything older than this; CI runs daily
UA = {"User-Agent": "texas-electricians-directory build (contact: repo owner)"}


def fetch(url, tries=3):
    for t in range(tries):
        try:
            with urlopen(Request(url, headers=UA), timeout=300) as r:
                return json.load(r)
        except Exception as e:
            if t == tries - 1:
                raise
            print(f"  retry {t+1} after {e}", flush=True)
            import time
            time.sleep(5)


def is_fresh(path, hours=FRESH_HOURS):
    import time
    return path.exists() and (time.time() - path.stat().st_mtime) < hours * 3600


def main():
    force = "--refresh" in sys.argv
    only = [a for a in sys.argv[1:] if not a.startswith("-")] or SUBTYPES
    for sub in only:
        first = RAW / f"tdlr_{sub}_0.json"
        if not force and is_fresh(first):
            print(f"{sub}: cached copy is less than {FRESH_HOURS}h old, skipping")
            continue
        page = 0
        total = 0
        while True:
            out = RAW / f"tdlr_{sub}_{page}.json"
            url = f"{BASE}?$limit={PAGE}&$offset={page*PAGE}&license_subtype={sub}&$order=license_number"
            print(f"{sub}: fetching page {page} ...", flush=True)
            rows = fetch(url)
            payload = json.dumps(rows)
            if out.exists():
                try:
                    if out.read_text() == payload:
                        print(f"{sub}: page {page} unchanged ({len(rows)} rows) — keeping the old file date")
                        total += len(rows)
                        if len(rows) < PAGE:
                            break
                        page += 1
                        continue
                except OSError:
                    pass
            out.write_text(payload)
            total += len(rows)
            print(f"{sub}: page {page} -> {len(rows)} rows (running {total})")
            if len(rows) < PAGE:
                stale = page + 1
                while (RAW / f"tdlr_{sub}_{stale}.json").exists():
                    (RAW / f"tdlr_{sub}_{stale}.json").unlink()
                    print(f"{sub}: removed stale page {stale} from an earlier larger pull")
                    stale += 1
                break
            page += 1
        print(f"{sub}: {total} rows total")

    # The dataset's own "last changed" timestamp — the honest basis for the page's "as of" date.
    # File mtimes cannot be used: CI checks out fresh files, so they always read as "now".
    try:
        _cat = json.load(urlopen(Request("https://data.texas.gov/api/views/7358-krk7.json", headers=UA), timeout=120))
        _ts = _cat.get("rowsUpdatedAt")
        if _ts:
            from datetime import datetime as _dt, timezone as _tz
            _d = _dt.fromtimestamp(_ts, _tz.utc).date().isoformat()
            (RAW / "dataset_updated.txt").write_text(_d + "\n")
            print(f"dataset last updated by the publisher: {_d}")
    except Exception as e:
        print(f"could not read dataset metadata (keeping the previous data date): {e}")


if __name__ == "__main__":
    main()