# "Cron GAGAL Errno 103" that is really the keeper killing the live gateway

Worked case 2026-12-30. A `no_agent` cron job alerted
`⚠️ Susun email GAGAL (exit 1, cubaan 1/3)` with
`ConnectionAbortedError: [Errno 103] Software caused connection abort` inside `ssl.py read()`.
The script was fine. The gateway hosting the cron worker had been SIGTERMed under it.

## The chain, with the exact evidence

| # | Evidence (quoted from the live logs) | Meaning |
|---|---|---|
| 1 | `logs/keeper.log`: `2026-12-30 14:24:08 konsol tidak jawab (000) cubaan 1` | console already unresponsive before the kill |
| 2 | `logs/keeper.log`: `2026-12-30 14:25:08 BUNUH runsv yatim pid=29786 (pokok lama)` | keeper's orphan cleanup |
| 3 | `logs/gateway.log`: `14:25:08,636 WARNING gateway.run: Shutdown context: signal=SIGTERM under_systemd=no parent_pid=29786 parent_name=linker` | the **live** gateway was a child of that tree |
| 4 | `gateway.log`: `Gateway drain timed out after 0.0s with 0 active agent(s), 3 in-flight cron job(s)` then `marked 3 in-flight cron job(s) interrupted: 69bb63a520ac, 1be2b26ef522, 1f4e034c2ea7` | which jobs died, by id |
| 5 | `ps -eo pid,ppid,etime,args \| grep cloudflared` → two tunnels: one under `runsvdir → runsv hermes-dash-tunnel → dash_tunnel.sh`, one with `PPID 1` | root cause of the "orphan" verdict |
| 6 | `cron/executions.db` → the three jobs keep `status='unknown'`, `finished_at` set by the restart | `unknown` = killed, **not** a code fault |
| 7 | manual `bash ~/.hermes20/scripts/email_auto.sh` 3 min later → `rc=0`, 60 s, mails filed | script healthy; the failure was environmental |
| 8 | `ps -e \| wc -l` 34 before, 28 after killing the duplicate tunnel | over the Android ~32 ceiling |

## Rule

`status='unknown'` in `executions.db` plus a `SIGTERM … parent_name=linker` line plus a
`BUNUH runsv yatim` line within ~2 s of the job's start = **the supervisor cleanup killed the job**.
Do not patch the script for that incident; patch the *kill*, and say so plainly.

## Order that fixes it without killing the wrong tree

```bash
# 1. map the trees before signalling anything
ps -eo pid,ppid,etime,args | grep -E "cloudflared|dash_tunnel|runsv" | grep -v grep
#    keep the tree rooted at runsvdir; the one whose parent is PID 1 is the orphan
# 2. kill the orphan by PID (never pkill -f; see pitfall 2)
kill <orphan_ppid> <orphan_child>
# 3. prove the survivor
ps -eo pid,ppid,args | grep cloudflared | grep -v grep          # exactly one
grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' logs/hermes-dash-tunnel.log | tail -1
curl -s -o /dev/null -w "%{http_code}\n" "$(grep -o 'https://[^/]*' /sdcard/Documents/UIM/KONSOL-URL.txt | head -1)"
# 4. prove the gateway + one real cron run after the event
sv status hermes-gateway
grep -c "Connected to Telegram (polling mode)" logs/gateway.log
cronjob action='run' job_id=<id>        # must end with status completed, not unknown
```

After any kill wave, also confirm the endpoint file matches the **surviving** tunnel: whichever
process started last wins the URL, so a stale `KONSOL-URL.txt` can point at the copy you just killed
(the quick tunnel mints a new hostname on every start).

## Related symptoms the same root cause produced

- Console HTTP `000` at 14:24 and 14:27 while `127.0.0.1:8787` answers `200` minutes later.
- Process count 34 > Android ~32, RAM 7.5/11.4 GB with ~4.9 GB swap in use — the pressure is what
  makes the keeper "help", so quote the count when reporting.
- A duplicated 15-minute cron job and 10-minute cron job hitting the same mailbox in the same second
  (see `email-inbox-triage` → one cron writer per mailbox); that concurrency bug is separate and
  still needs its own fix.
