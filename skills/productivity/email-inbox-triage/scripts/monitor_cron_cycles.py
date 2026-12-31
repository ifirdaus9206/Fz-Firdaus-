#!/usr/bin/env python3
"""Pantau N kitaran seterusnya bagi satu kerja cron Hermes, kemudian cetak laporan bukti.

Guna bila pengguna berkata "pantau 3 kitaran akan datang dan lapor status sebenar".
Tidak menyentuh apa-apa — baca sahaja (executions.db dibuka mode=ro).

    python3 monitor_cron_cycles.py <job_id> [--cycles 3] [--timeout 45] [--log PATH ...]

Jalankan sebagai proses latar supaya sesi tidak tersekat, contoh:
    terminal(background=True, notify_on_complete=True,
             command="python3 .../monitor_cron_cycles.py 69bb63a520ac --cycles 3 > out.txt 2>&1")

Nota: kerja cron yang dicipta dari sesi CLI tidak dihantar balik ke terminal itu —
jadi pemantauan dalam-sesi mesti proses latar, bukan cronjob baharu.

Status yang dilaporkan: completed / unknown (= dibunuh semasa berjalan) / error.
Keluar bila N 'completed' dikesan atau had masa tamat, mana dahulu.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
DEFAULT_LOGS = [HOME / "vault/email-inbox/_auto.log", HOME / "vault/email-inbox/_autosort.log"]


def baca(db: Path, job: str, sejak: str) -> list[dict]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        cols = [d[1] for d in con.execute("PRAGMA table_info(executions)")]
        rows = con.execute(
            "select * from executions where job_id=? and started_at>=? order by started_at",
            (job, sejak),
        ).fetchall()
    finally:
        con.close()
    return [dict(zip(cols, r)) for r in rows]


def saiz(p: Path) -> str:
    return f"{p.stat().st_size} bait" if p.exists() else "(tiada)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job_id")
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=45, help="minit")
    ap.add_argument("--interval", type=int, default=30, help="saat antara semakan")
    ap.add_argument("--log", action="append", default=None)
    a = ap.parse_args()

    db = HOME / ".hermes20/cron/executions.db"
    if not db.exists():
        print(f"TIADA_DB: {db}")
        return 2
    logs = [Path(p) for p in (a.log or DEFAULT_LOGS)]
    mula = datetime.now().isoformat()
    had = time.time() + a.timeout * 60
    dilihat: dict[str, dict] = {}
    print(f"PEMANTAU MULA {mula} — menunggu {a.cycles} kitaran kerja {a.job_id}")

    while time.time() < had:
        for d in baca(db, a.job_id, mula):
            if d["started_at"] in dilihat:
                continue
            dilihat[d["started_at"]] = d
            print(f"  larian {d['started_at'][:19]} status={d['status']} "
                  f"siap={d.get('finished_at') or '-'}")
        if sum(1 for d in dilihat.values() if d["status"] == "completed") >= a.cycles:
            break
        time.sleep(a.interval)

    rows = baca(db, a.job_id, mula)
    print("\n=== RINGKASAN ===")
    print(f"larian dikesan: {len(rows)}")
    for d in rows:
        print(f"  {d['started_at'][:19]} -> {d['status']}")
    if rows:
        print(f"semua completed: {all(d['status'] == 'completed' for d in rows)}")
        print(f"ada unknown/error: {any(d['status'] != 'completed' for d in rows)}")
    else:
        print("tiada larian dalam tempoh pantau — semak schedules di cronjob action='list'")
    for p in logs:
        print(f"\n=== ekor {p.name} (saiz {saiz(p)}) ===")
        if p.exists():
            ekor = [x for x in p.read_text(errors="ignore").splitlines() if x.strip()][-5:]
            for x in ekor:
                print("  " + x[:150])
    return 0


if __name__ == "__main__":
    sys.exit(main())
