#!/usr/bin/env python3
"""Verifikasi ad-hoc (BUKAN suite rasmi) untuk cron e-mel IMAP.

Kenapa ada fail ini: perubahan pada pembalut cron (corak retry) dan pada penulisan log
autosort.py tidak boleh diuji dengan "jalan sekali ke Gmail" — larian sebenar tidak boleh
memaksa `ConnectionAbortedError [Errno 103]`, jadi lulus cuma bermakna rangkaian sihat.
Skrip ini menguji TINGKAH LAKU kod tanpa rangkaian dan tanpa menyentuh mel sebenar:

  1. sintaks `bash -n` pada pembalut cron + auto.sh
  2. auto.sh benar-benar cuba semula bila autosort.py keluar dengan
     `ConnectionAbortedError: [Errno 103]` (python palsu dalam PATH, sandbox HOME)
  3. autosort.py hanya menulis baris yang DIPINDAHKAN ke _autosort.log
     (IMAP palsu + `autosort.LOG` ditukar ke fail sementara)

Guna:
    python3 scripts/verify_email_cron.py            # cetak PASS/FAIL, exit 0 bila semua lulus
    python3 scripts/verify_email_cron.py | tee /data/data/com.termux/files/usr/tmp/hermes-verify-email-cron.out.txt

Kekalkan fail `.out.txt` sebagai bukti, padam hanya salinan skrip sekali-pakai.
Overrid jika laluan berbeza: AUTO_SH, AUTOSORT_DIR, WRAPPER_SH.
Had yang jujur: IMAP palsu, bukan Gmail; ia menguji tindak balas kod, bukan rangkaian.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME = Path.home()
AUTO_SH = Path(os.environ.get("AUTO_SH", HOME / "vault/email-inbox/auto.sh"))
AUTOSORT_DIR = Path(os.environ.get("AUTOSORT_DIR", HOME / "vault/email-inbox"))
WRAPPER_SH = Path(os.environ.get("WRAPPER_SH", HOME / ".hermes20/scripts/email_autosort.sh"))

fails: list[str] = []


def cek(nama: str, ok: bool, bukti: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + nama + (f"  [{bukti}]" if bukti else ""))
    if not ok:
        fails.append(nama)


# ---- 1. sintaks -------------------------------------------------------------
for p in (AUTO_SH, WRAPPER_SH):
    if not p.exists():
        cek(f"wujud {p.name}", False, str(p))
        continue
    r = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True)
    cek(f"sintaks {p.name}", r.returncode == 0, r.stderr.strip()[:80])

# ---- 2. retry pada auto.sh (python palsu) ----------------------------------
sb = Path(tempfile.mkdtemp(prefix="hermes-verify-home-"))
try:
    inbox = sb / "vault/email-inbox"
    inbox.mkdir(parents=True)
    shutil.copy(AUTO_SH, inbox / "auto.sh")
    binp = sb / "bin"
    binp.mkdir()
    bil = sb / "kira.txt"
    shim = binp / "python"
    shim.write_text(
        "#!/bin/bash\n"
        'case "$*" in\n'
        "  *autosort.py*)\n"
        f'    n=$(( $(cat {bil} 2>/dev/null || echo 0) + 1 )); echo $n > {bil}\n'
        '    if [ "$n" -eq 1 ]; then\n'
        '      echo "ConnectionAbortedError: [Errno 103] Software caused connection abort" >&2\n'
        "      exit 1\n"
        "    fi\n"
        '    echo \'--- RINGKASAN: {"PROMOSI": 0, "KERJA": 0, "PENTING": 0, "INBOX": 0}\'\n'
        "    exit 0 ;;\n"
        "esac\n"
        "exit 0\n"
    )
    shim.chmod(0o755)
    env = {**os.environ, "HOME": str(sb), "PATH": f"{binp}:{os.environ['PATH']}"}
    t0 = time.time()
    r = subprocess.run(
        ["bash", str(inbox / "auto.sh")], capture_output=True, text=True, env=env, timeout=180
    )
    dt = time.time() - t0
    cubaan = int(bil.read_text().strip() or 0)
    cek("retry selepas Errno 103 (autosort.py dicuba 2x)", cubaan == 2, f"cubaan={cubaan}, {dt:.0f}s")
    cek("tiada mesej GAGAL bila cubaan ke-2 berjaya", "GAGAL" not in r.stdout, r.stdout.strip()[:60])
    cek("auto.sh keluar 0", r.returncode == 0, f"rc={r.returncode}")
finally:
    shutil.rmtree(sb, ignore_errors=True)

# ---- 3. log autosort.py hanya simpan baris dipindahkan ---------------------
sys.path.insert(0, str(AUTOSORT_DIR))
try:
    import autosort  # noqa: E402
except Exception as e:  # pragma: no cover - laluan salah
    cek("import autosort", False, repr(e)[:80])
    print("\nHASIL:", f"{len(fails)} GAGAL -> {fails}")
    raise SystemExit(1)

LOG = Path(tempfile.mkdtemp(prefix="hermes-verify-log-")) / "_autosort.log"
HEADERS = {
    b"1": b"From: Shopee <info@newsletter.shopee.com.my>\r\nSubject: Flash sale hari ini\r\n\r\n",
    b"2": b"From: Kawan <kawan@example.com>\r\nSubject: Jumpa esok\r\n\r\n",
}


class FakeIMAP:
    """Cukup untuk cmd_run(): tiada soket, tiada kelayakan, tiada mel sebenar bergerak."""

    capabilities = ()

    def select(self, *a, **k):
        return "OK", [b"1"]

    def expunge(self):
        return "OK", [b"1"]

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            return "OK", [b"1 2"]
        if cmd == "FETCH":
            return "OK", [(b"meta", HEADERS[args[0]])]
        if cmd in ("COPY", "STORE"):
            return "OK", [b"1"]
        raise AssertionError(cmd)


try:
    autosort.LOG = LOG
    autosort.cmd_run(FakeIMAP(), 400, apply=True)
    baris = [l for l in LOG.read_text().splitlines() if l.strip() and not l.startswith("##")]
    cek("log simpan e-mel PROMOSI yang dipindahkan", any("\tPROMOSI\t" in l for l in baris))
    cek("log TIDAK simpan e-mel yang kekal di INBOX", not any("\tINBOX\t" in l for l in baris))
    cek("saiz log kecil (< 500 bait)", LOG.stat().st_size < 500, f"{LOG.stat().st_size} bait")
finally:
    shutil.rmtree(LOG.parent, ignore_errors=True)

print("\nHASIL:", "SEMUA LULUS" if not fails else f"{len(fails)} GAGAL -> {fails}")
raise SystemExit(1 if fails else 0)
