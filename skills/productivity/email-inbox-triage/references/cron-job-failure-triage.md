# Cron job failure triage (applies to every script job, not just email)

Use when the user pastes a delivery alert such as
`⚠️ Susun email GAGAL (exit 1, cubaan 1/3)` plus a Python traceback, or asks
"semak kenapa cron ni gagal". The deliverable is a cause with evidence — not a retry, not a guess.

## Order of investigation (cheap → expensive)

1. **List jobs** — `cronjob action='list'`. Note every job with `last_status='error'` and its
   `last_run_at`. **Several jobs erroring at the same second** is the strongest signal: they were
   killed together, not broken individually.
2. **Run the script by hand, timed** — `time bash ~/.hermes20/scripts/<job>.sh; echo rc=$?`.
   Success now ⇒ the failure was environmental (collision, kill, network stall). Say that plainly
   instead of inventing a code bug. Record wall time: a 60 s+ run on mobile data gets cut eventually.
3. **Execution ledger** — `~/.hermes20/cron/executions.db`, sqlite table `executions`
   (`job_id, status, claimed_at, started_at, finished_at, error`). `status='unknown'` = claimed but
   never reported back ⇒ the runner died mid-run (gateway restart, keeper kill, OOM). That distinguishes
   "script wrong" from "process killed". Quick read:

   ```bash
   cd ~/.hermes20/cron && python3 -c "
   import sqlite3; c=sqlite3.connect('executions.db'); cur=c.cursor()
   cols=[d[1] for d in cur.execute('PRAGMA table_info(executions)')]
   for r in cur.execute('select * from executions order by rowid desc limit 14'):
       d=dict(zip(cols,r)); print(d['job_id'], d['started_at'], d['status'], d['error'])"
   ```

4. **Per-job output** — `~/.hermes20/cron/output/<job_id>/<YYYY-MM-DD_HH-MM-SS>.md`; latest file is
   what the job printed before dying.
5. **Supervisors** — `tail ~/.hermes20/logs/keeper.log`; `grep -aE "restart|Starting|Gateway running"
   ~/.hermes20/logs/gateway.log | tail -20`. Keeper lines `konsol tidak jawab (000)` and
   `BUNUH runsv yatim` plus a gateway restart trace in the same minute = scheduler host restarted
   under a running job (that is why three jobs all show `unknown`).
6. **Schedule collisions** — intervals with a common multiple fire in the same second (10 min + 15 min
   → :00 and :30). Prove live with `ps -eo pid,etime,args | grep -E "<pattern>"` during a tick: two
   siblings with `etime` of a few seconds.
7. **The box, not just the job** — Android kills Termux under pressure: `ps -e | wc -l` (warns above
   ~30, ceiling ~32), `free -m` (swap), duplicate daemons (`ps -eo pid,etime,args | grep cloudflared`).
   Memory pressure is a real root cause for `ConnectionAbortedError`, not an excuse.

## Reading the alert itself

- `GAGAL (exit N, cubaan 1/3)` + traceback ⇒ the wrapper's retry loop **declined to retry**: the error
  text missed its case pattern. Bug is usually "retry list too narrow", not "job impossible".
- Wrapper prints the error but exits 0 on purpose (prevents re-alerting every tick). Keep it.
- Silent on success, speak only on failure (plus one 21:00 digest) is this user's standing rule.

## Fix map

| Symptom | Fix |
|---|---|
| Two jobs on one remote account/API | pause the duplicate (`cronjob action='pause'`); one writer per resource |
| Retry skipped a transient error | widen the retryable pattern; reconnect inside the retry |
| Run takes minutes | shrink the batch (`--max`, `--days N`) to fit between ticks |
| Killed by restart/kill wave | fix the supervisor (keeper/gateway), not the job |
| Log grown to tens of MB | rotate to `~/.hermes20/backups/`; stop the job writing full listings |
| Duplicate daemon after a kill wave | `ps -eo pid,ppid,etime,args`; kill the tree whose parent is not `runsvdir`, keep the supervised one, then re-read the published URL file and `curl` it before quoting the link |

Never delete a job's data store unattended; never loosen a guard (e.g. `backup_github.sh` credential
scan) to turn a red job green.

## Proving the fix without waiting on the network

A live rerun cannot prove a retry patch: the abort is intermittent, so a green run only means the
network was healthy that minute. Test the *behaviour* offline with
`scripts/verify_email_cron.py` (bash -n on both wrappers; fake `python` on `PATH` inside a throwaway
`HOME` that returns `ConnectionAbortedError [Errno 103]` on the first call and succeeds on the second;
`FakeIMAP` + redirected `autosort.LOG` to check what the log keeps). Persist the output:

```bash
python3 ~/.hermes20/skills/productivity/email-inbox-triage/scripts/verify_email_cron.py \
  | tee /data/data/com.termux/files/usr/tmp/hermes-verify-email-cron.out.txt
```

Report it as *ad-hoc behaviour proof*, honestly bounded: no official suite exists in this repo, the
fake is not Gmail, and `Errno 103` cannot be forced on a real socket. Pair it with one real run
(`rc=0`, elapsed seconds) and one `cronjob action='run'` (`execution_success: true`).

### Keep the harness on disk — deleting it re-opens the work as "unverified"

Verified 2026-12-30: harness ran green, was deleted as tidy-up, and the runtime immediately demanded
fresh verification again — a deleted script stays on the changed-path list, so proof and files stop
matching. Leave the harness **and** its `.out.txt` beside the code
(`/data/data/com.termux/files/usr/tmp/hermes-verify-<topic>.py` + `.out.txt`), state in the reply that
they are retained on purpose, and offer removal as a numbered option instead of doing it silently.

One harness covering every changed file beats three throwaway probes: `bash -n` per wrapper, retry
shim, log-slim filter, rotation, ledger counting — 13 assertions in a single pass is easier to report
than a scattershot of small tests.

### Point the test at a temp tree, or it pollutes real state

Rotation and log-slim tests write real archives if aimed at the live config. Set `ROTATE_EXTRA` (and a
fake `HOME`) to a `tempfile.mkdtemp(prefix="hermes-verify-…")` tree, assert there, `shutil.rmtree` it —
and if a test ever produced `~/.hermes20/backups/<name>-<date>.log.gz`, delete that junk archive and
`ls -l` the dir before claiming backups are clean.

## Rotating logs that live outside `~/.hermes20/logs`

`rotate_logs.sh` only walked its own log dir, so `~/vault/email-inbox/*.log` grew unbounded. Widened
2026-12-30 with an env-overridable extra root:

```bash
EXTRA_DIRS="${ROTATE_EXTRA:-$HOME/vault/email-inbox}"   # 2 MB ceiling: gzip to backups/, then truncate
```

Recipe worth reusing: extra dirs get `gzip -c "$f" > ~/.hermes20/backups/<name>-$(date +%Y%m%d).log.gz`
**then** `: > "$f"` — a bare truncate throws away the last hour of evidence; the main log dir keeps its
plain 5 MB truncate. `--dry-run` must print intent and change nothing. Prove on a throwaway dir: 3 MB
file → 0 bytes + non-empty `.gz`, a 1 KB file untouched, dry-run leaves the 3 MB intact. Reading
`ROTATE_ROOT`/`ROTATE_EXTRA` from the environment is what makes that test possible without a copy.

## Watching the next N ticks ("pantau 3 kitaran dan lapor")

A CLI session cannot receive a cron delivery, and blocking the reply for 30 minutes is not an option.
Use `scripts/monitor_cron_cycles.py <job_id> --cycles 3` as a **background** process
(`background=True, notify_on_complete=True`). It snapshots `executions.db` from its own start time,
prints one line per tick, stops after N `completed` runs or a timeout, then prints per-run status plus
the watched log tails and sizes. Launch it in the same turn as the fix report and say it is running —
and when it finishes, quote the real statuses (`unknown` included), not a promise that it worked.

## Two traps hit while doing this repair

- **`write_file` does not normalise `..`.** A path like
  `~/.hermes20/scripts/../vault/email-inbox/auto.sh` creates a NEW `~/.hermes20/vault/email-inbox/`
  tree and leaves the real wrapper untouched — the only warning is `dirs_created: true` in the result.
  `write_file`/`patch` do not validate that the resolved path is where you think. Always pass the
  already-resolved absolute path, then `ls -l <intended file>` to prove it changed, then
  `test -d <stray path> && rm -rf <stray path>` after checking it holds only your file.
- **Log-slimming changes what a future reader sees.** After the 2026-12-30 fix, `_autosort.log` holds
  only the `## … RINGKASAN` header plus rows that were actually moved (~180 bytes per run, was ~36 KB).
  A sparse log is the fix working, not a symptom — do not "restore" the full listing to make it look
  familiar.

## Report shape

`PUNCA (n lapis)` with one evidence line per cause → `BUKTI IA MASIH BOLEH JALAN` (manual `rc` + timing
+ any later green tick) → `MASALAH SAMPINGAN` → 3–4 numbered options, one being "buat semua".
