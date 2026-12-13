# Handoff: NBA Final Score bot (written 2026-12-13, about 05:10 UTC)

This hands the work from one Claude chat to the next. It describes the repo and setup as of
the commit that adds this file. No secret values appear here. Each secret is described by
whether it exists and where it lives, never by its value.

---

## 0. Read this first (urgent)

1. **No scheduled GitHub run has been seen yet.** The workflow was added at about 03:25 UTC on
   2026-12-13. Every GitHub run since then was started by hand with "Run workflow". The
   scheduled starts at 03:37, 03:52, 04:07, ... and 05:07 UTC left no trace in the repo.
   (Runs that post commit `lock runnervm…`, `progress` and `check done`.) Runs that post
   nothing leave no commit, so this can't be proven from the repo alone. However, at 05:10
   UTC **DEN @ UTAH was final and unposted**, and a scheduled run would have posted it. Neil
   wants this to run **with no manual presses**. Confirm that schedules fire, or add another
   trigger (see section 6).
2. **NBA_BOT_KEY should be rotated.** Its value was shown in plain text in the old chat, and
   it is still in the prompts of 8 disabled Claude scheduled tasks. The repo is now
   **public**, so anyone holding that key could decrypt any version of `secrets.enc` in the
   git history. That file holds the X app client ID and secret plus every account's X
   tokens. Nothing has been rotated yet. See section 2.
3. **Save the key before deleting the old scheduled tasks.** A GitHub Actions secret can't be
   read back. After the old tasks are deleted, nobody can decrypt `secrets.enc` locally
   unless Neil has the key stored somewhere, or rotates to a new key that he stores. Local
   decryption is needed for connecting new teams. So rotate first, or make sure Neil has
   the key in a password manager.

---

## 1. What was built and why

### Before (being retired)
Claude scheduled tasks ran the bot from short-lived cloud sessions using `cloud_run.py`:
- **"NBA bot daily planner"** ran `cloud_run.py plan` twice a day. It then moved 8 one-shot
  tasks, "NBA post check 1–8", to the computed check times. Each check ran
  `cloud_run.py check --max-minutes 9`.
- **This broke:** a scheduled (unattended) Claude run may not create or change other scheduled
  tasks. The platform requires a live approval from the user, so the planner could never
  reschedule the checks. Neil wanted it fully automatic, so the work moved to GitHub Actions.

### Now: GitHub Actions
- **Repo state, unchanged:** `state.json` records what was posted. `secrets.enc` holds `.env`
  and `tokens/*.json`, encrypted with Fernet using `NBA_BOT_KEY`. Both are committed and pushed
  after every cycle. A lock file `run.lock`, claimed with an atomic git push, stops two runs
  posting at once (cloud_run.py `claim_lock`, `extend_lock`, `release_lock`).
- **`.github/workflows/post-check.yml`**, job `check`, has these steps:
  1. **Get the repo:** a plain `git clone` using `github.token`. **This repo uses SHA-256 git
     objects** (`git rev-parse --show-object-format` prints `sha256`). `actions/checkout`
     can't fetch it ("mismatched algorithms: client sha1; server sha256"), which made run #1
     fail.
  2. **Long or short run?** `gh api repos/<repo> --jq .private`. A public repo gets a long run
     (`--max-minutes 330`, `GATE_MODE=long`). A private repo gets a short run
     (`--max-minutes 25`).
  3. setup-python 3.12, then `.github/gate.py` (needs only `requests`). It writes `due=true/false`.
  4. If due and the `NBA_BOT_KEY` secret exists: `pip install -r requirements.txt`, then
     `python cloud_run.py check --max-minutes <30-minute or 330-minute value from step 2>`.
     Rendering uses the runner's preinstalled `/usr/bin/google-chrome` (`cmd_check` sets
     `CHROME_PATH`), so there's no `playwright install`.
  - `permissions: contents: write`, `concurrency: group nba-bot, cancel-in-progress: false`.
    GitHub keeps only one pending run in the queue. Other pending runs are cancelled, which
    does no harm. `timeout-minutes: 355`.
- **`.github/gate.py`** is a cheap pre-check, so the full bot runs only when useful.
  - It lists tracked, unposted games for today and yesterday, using the same rules as
    `cloud_run.tracked` and `max_game_age_hours`.
  - **Short mode:** it estimates the real minutes left from ESPN's period and clock. It counts
    2.3 real minutes per game minute, plus halftime 15, plus 2.5 per quarter break, plus a
    4-minute end buffer.
    - If a game is final, it sets `due=true`.
    - If a game should end within the gap to the next scheduled run plus 3 minutes, it polls
      ESPN every 60 s until the game is final (cap: gap + 10 minutes), then sets `due=true`.
    - Otherwise it sets `due=false` within seconds.
    - `gap_to_next_run()` must match the cron lines: 15 minutes during UTC hours 2–6, else 30.
  - **Long mode:** `due=true` once any tracked, unposted game is final, under way, or tips off
    within `LEAD_MIN` = 35 minutes. `cloud_run.py check --max-minutes 330` then loops
    (`poll_seconds`) and posts each game as it settles. It stops when nothing is pending or the
    time is used up. Its pending horizon is the time left minus 3 minutes, from tip-off +
    `earliest_finish_minutes`.
  - On an ESPN error it returns `due=true` and lets the full check try.
- **Schedule**, written in UTC. ET is shown for winter; summer clocks run an hour later.
  - `37 17,18 * * *`: 12:37 and 1:37 PM ET.
  - `7,37 19-23,0,1 * * *`: every 30 minutes from 2:07 to 8:37 PM ET.
  - `7,22,37,52 2-6 * * *`: every 15 minutes from 9:07 PM to 1:52 AM ET.
  - `7,37 7 * * *`: 2:07 and 2:37 AM ET.
  - In long mode most of these are backups. A start that finds a long run active waits in the
    queue, then exits fast.
  - `workflow_dispatch` is also enabled, for manual runs.
- **Public-repo decision:** a private repo on the free plan gets 2,000 Actions minutes a month.
  Each short run bills at least 1 minute, and long runs would need about 9,000 minutes a month.
  Neil chose public, so standard runners are free with no minute cap. Before he switched, the
  whole git history (63 commits) was scanned for keys, tokens, passwords, private keys and
  personal emails. Nothing was found, and the X credentials only ever exist inside
  `secrets.enc`. Neil flipped visibility himself (Settings › General › Danger Zone), because the
  Claude session wasn't allowed to change repository settings. **The repo is public now**
  (confirmed via the API).
- **Other changes this session:**
  - `config.json`: `settle_minutes` 8 → 3, `poll_seconds` 120 → 60. Neil asked for faster
    posting.
  - `cloud_run.py`: `extend_lock` rewrites the lock only when fewer than 6 minutes remain, so
    long runs don't commit every minute.
  - README: "(default 8)" → "(default 3)".

---

## 2. Secrets

| Secret | Exists? | Where it lives |
|---|---|---|
| `NBA_BOT_KEY` (Fernet key) | Yes | GitHub repo › Settings › Secrets and variables › Actions › `NBA_BOT_KEY` (added by Neil on 2026-12-13). Also in plain text in the prompts of the 8 disabled Claude tasks "NBA post check 1–8". It was also shown in the old chat, which is being deleted. |
| Same key as `secrets.enc`? | **Yes.** GitHub runs decrypted `secrets.enc` and posted NY @ MIA and MIN @ PHX with it. | |
| `.env` (X_CLIENT_ID, X_CLIENT_SECRET for the X app) | Yes | Only inside `secrets.enc` (in the repo). `.env` is gitignored. |
| `tokens/LAL.json`, `tokens/ATL.json` (X OAuth2 user tokens, with refresh) | Yes | Only inside `secrets.enc`. `tokens/` is gitignored. Runs re-encrypt after refreshes. |

- **Rotated:** nothing. No key, client secret or token was rotated.
- **Recommended rotation**, done while holding the repo lock (see the snippet in section 3). Do
  it in one sitting:
  1. In the X developer portal, regenerate the app's **client secret**. Old refresh tokens
     sitting in git history then can't be used without the new secret.
  2. Generate a new Fernet key:
     `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
     Don't print it in logs or chat. Have Neil store it in a password manager.
  3. Under the lock: `unlock_secrets()` with the old key, then put the new client secret in
     `.env`. Then set `NBA_BOT_KEY` to the new key and call `lock_secrets()`. It re-encrypts,
     because decrypting with the new key fails. Commit `secrets.enc`.
  4. Right away, update the GitHub Actions secret `NBA_BOT_KEY` to the new key. Runs between
     steps 3 and 4 will fail to decrypt.
  5. Delete the 8 disabled "NBA post check" Claude tasks, which contain the old key.
  - Optionally, reconnect each account afterwards to get fresh tokens.

---

## 3. Accounts

| Team | Handle | Connected | Enabled |
|---|---|---|---|
| LAL | @LALFinalScore | Yes (before this session) | Yes |
| ATL | @ATLFinalScore | Yes (2026-12-13, about 05:04 UTC) | Yes |
| all others | `REPLACE_*_handle` | No | No |

**How ATL was connected** (two-step OAuth, from a cloud session):
1. Set `accounts.ATL.handle` = `ATLFinalScore` in `config.json` and committed it.
2. With `NBA_BOT_KEY` in the environment: `python cloud_run.py unlock-secrets`, which restores
   `.env` and `tokens/`. Then `python connect_account.py ATL --url`, which prints an X authorize
   link and saves `tokens/.pending.json`. The redirect is `http://127.0.0.1:8765/callback`.
3. Neil, logged in to X as @ATLFinalScore, opened the link and approved it. He pasted back the
   `127.0.0.1:8765/callback?state=…&code=…` address his browser landed on. The code expires
   within minutes.
4. `python connect_account.py ATL --finish '<that URL>'`. It exchanges the code, checks via
   `/users/me` that the username matches the configured handle, and writes `tokens/ATL.json`.
5. Saved under the repo lock, so a running GitHub check couldn't overwrite `secrets.enc` with
   its copy that lacked ATL. Re-unlocking also picks up any LAL token a run had refreshed in the
   meantime:
   ```python
   import json, sys; sys.path.insert(0, '.'); import cloud_run as c
   assert c.claim_lock(wait_minutes=15)
   c.unlock_secrets()                      # latest .env + tokens from the repo
   # restore the new tokens/<TEAM>.json saved aside before this step
   # set accounts.<TEAM>.enabled = true in config.json
   c.lock_secrets()
   c.release_lock()
   c.git('add', 'config.json', 'secrets.enc')   # explicit add: see bug 1 in section 5
   c.git('commit', '-q', '-m', 'Connect <TEAM>')
   c.git('push', '-q')
   ```
   Before claiming the lock, the working tree must be clean, because `claim_lock` runs
   `git pull --rebase`. Copy the new token file aside, `git checkout -- config.json secrets.enc`,
   then run the snippet.
6. Verified by unlocking from the committed `secrets.enc` and running the X client's
   `.verify()` for `('ATL', 'ATLFinalScore')`. The verify didn't refresh the token: the local
   copy still matched the repo copy.

**To connect the next team:** use the same steps with its key, e.g. `BOS`. Team keys are ESPN
abbreviations: GS, NO, NY, SA, UTAH, WSH; the rest are the usual three letters.
- **Before starting:** Neil creates the X account (address in `config.json`, e.g.
  `celtics@neilm7.com`). He turns on the **Automated** label, linked to his personal account,
  and marks it as a fan account in the name or bio.
- `connect_account.py` refuses to save if the approving account doesn't match the handle.
- On his own computer, `python connect_account.py TEAM` (one step) catches the redirect
  automatically. He then still needs the lock-protected save into `secrets.enc`, which needs
  the key locally.

---

## 4. Test settings and going live

- **`post_all_games_to: "LAL"`:** test mode. The one enabled account posts **every** game,
  written from its own team's side if it played, else from the winner's. Other accounts,
  including ATL now, post nothing while this is set. It was set before this session
  (commit `cc04f49`), to exercise rendering and posting across many games with one account.
- **Is the test finished?** Not decided. LAL posted 7 threads tonight (see section 5). Claude
  asked Neil whether to switch it off so ATL posts Hawks games and LAL only Lakers games. He
  hadn't answered when the chat ended.
- **Before going live:**
  - Set `post_all_games_to` to `null`.
  - Decide what to do with the LAL test posts already on X (non-Lakers games). Not discussed.
  - `dry_run` is already `false`, so posting is live.
  - Keep `settle_minutes: 3` only if stat corrections after posting don't become a problem.
    The old value was 8. On NY @ MIA tonight, ESPN changed the box score twice in the first 6
    minutes after the final. What changed is unknown: the bot stores only a fingerprint.
  - `mode: full_thread` (matchup card plus two box-score replies) is unchanged.
  - Make sure every enabled account has the Automated label and fan-account marking.

---

## 5. Current state

**Posts** (`state.json`). All on @LALFinalScore, in test mode:

| Game | Posted (UTC) | Posted by |
|---|---|---|
| MIL @ MEM | 03:04 | Claude check task |
| CHA @ WSH | 03:04 | Claude check task |
| ORL @ PHI | 03:34 | Claude check task |
| GS @ CLE | 03:38 | Claude check task |
| NY @ MIA | 04:24 | GitHub Actions (manual run) |
| MIN @ PHX | 04:38 | GitHub Actions (same manual run) |
| event 401937115 | (older, done) | |

**Not posted** at 05:10 UTC: **DEN @ UTAH (final)** and **ATL @ POR** (Q4, about 18 minutes
left). Both will post on the next run that starts; their age limit is 15 hours.

**GitHub runs.** Claude's session can't read the Actions run list (the proxy blocks Actions API
paths), so this comes from Neil's screenshots and the repo commits:
- **#1 (manual):** failed. `actions/checkout` hit the SHA-256 mismatch. Its re-run failed the
  same way, because re-runs reuse the original commit's workflow file.
- **#2 (manual, commit `fbe8dbe`):** success in 10 s. The gate found nothing close to ending.
- **#3 (manual):** about 10.5 minutes. NY @ MIA was final, but the box score was still
  changing; the run stopped at the 12-minute cap of that time. The cap was then raised to 25.
- **Next manual run (about 04:24–04:48):** posted NY @ MIA and MIN @ PHX.
- **Scheduled runs:** none observed (see section 0). **Long mode has never run.** The repo went
  public after the last run, so the public check, `GATE_MODE=long` and the 330-minute post
  step are untested on GitHub.

**Known bugs and rough edges:**
1. **`cloud_run.commit_push` can silently skip files.** It runs `git add` on its path list plus
   `run.lock`. After `release_lock()` has removed `run.lock` from the index, the path doesn't
   match, `git add` errors and nothing else gets staged. It runs with `check=False`, so nobody
   notices. Effects:
   - `check done` commits contain only the lock deletion, so state written in a run's last
     cycle can be lost.
   - It caused the first ATL save to commit only the lock (fixed by redoing it with an explicit
     add).
   - **Fix:** stage existing paths and `run.lock` in separate `git add` calls, or use
     `git add -A -- <paths>`, and check the return code.
2. **Scheduled triggers unconfirmed** (section 0).
3. Annotation: setup-python@v5 runs on deprecated Node 20. Harmless for now; consider moving
   to a newer major version.
4. **README is stale.** It references `nba-bot.service`, which isn't in the repo, and an Oracle
   server setup. It also doesn't describe the GitHub Actions setup or the two-step connect
   flow for cloud use.
5. The gate's time-left estimate is rough and only tuned against one night.
6. **Lots of commits:** `progress` commits happen whenever state changes during a run.
7. **`plan.json`**, `cloud_run.py plan` and `CHECK_OFFSETS_MIN`/`MAX_CHECKS` were only used by
   the old Claude planner. GitHub Actions doesn't use them, though `stored_checks()` still
   reads `plan.json` for snapshots.
8. **Tooling:** the repo's SHA-256 object format breaks tools that assume SHA-1, such as
   `actions/checkout`.

---

## 6. Unfinished work and next steps (in order)

1. **Get automatic starts working.** Neil explicitly wants no manual presses. During the next
   game evening, check whether scheduled runs appear, e.g. `lock runnervm…` commits around the
   first finishes, or posts without anyone pressing Run workflow. Neil was offered a check-in
   at 11 PM ET the next night; it was not scheduled.
   - If schedules still don't fire, add a second trigger that doesn't depend on GitHub's cron.
     Options:
     - an external cron service calling the `workflow_dispatch` API with a fine-grained token
       limited to this repo's Actions;
     - an always-on box such as the Oracle VM (a separate, earlier effort);
     - a push-based trigger.
   - Note: Claude scheduled tasks can't help. They can't change other tasks unattended, and
     this proxy blocks the Actions API.
2. **Rotate secrets** and delete the old Claude check tasks (section 2). First make sure Neil
   has the new key stored.
3. **Fix the `commit_push` bug** (section 5, bug 1).
4. **Decide on test mode:** set `post_all_games_to: null` when Neil confirms (question pending).
5. **Box-score correction log:** offered, not yet approved. When a final game's box score
   changes, log which player and stat changed (e.g. "Brunson AST 7→8") to the Actions output.
   That shows whether `settle_minutes: 3` is safe.
6. Watch the first **long-mode** evening for real; tune `LEAD_MIN` and the gate's estimates if
   needed.
7. Connect more teams (section 3).
8. Update the README for the Actions setup and cloud connect flow; remove stale server bits.
9. Optional: bump setup-python; reduce progress-commit noise.

---

## 7. Things Neil must do by hand (outside the repo)

- **X accounts:** turn on the **Automated** label (Settings › Your account › Account information
  › Automation, linked to his personal account) and mark fan accounts in the name or bio. ATL
  was reminded; whether it's done is unknown. LAL's status is also unconfirmed.
- **X developer portal:**
  - Regenerate the client secret during rotation (section 2).
  - Keep the callback URI `http://127.0.0.1:8765/callback` and Read and write permissions.
  - Keep API credits funded.
- **GitHub:**
  - Update the `NBA_BOT_KEY` Actions secret after rotation. Only Neil can do this; the Claude
    session can't change Actions secrets or repository settings.
  - Keep the repo public, or long runs will be disabled automatically and minutes will cost.
  - Start manual runs (Actions › NBA post check › Run workflow) only as a fallback.
- **Keep `NBA_BOT_KEY` (or its replacement) in a password manager.** GitHub won't show it
  again.

---

## 8. Old Claude scheduled tasks and the dashboard

- **All disabled** on 2026-12-13 at Neil's request ("stop Claude checks and use only GitHub").
  Nothing depends on them:
  - "NBA bot daily planner" (`trig_013aBe79iDXLrr29AdsgPggT`, cron 5:23 AM / 3:23 PM ET).
  - "NBA post check 1–8":
    - `trig_01BzukU9bCy7Lamv5fTF2TQo`
    - `trig_015TN85aATXAZrTZJ37Uajrs`
    - `trig_01V4FvXtgFa8kAkm8Q5DDHdq`
    - `trig_01Hn9Yqq8hHGhNhcSBmLVyrY`
    - `trig_01WamqhvsMHG4hFmwm38YyPq`
    - `trig_0133W9ixiwjGtoJhCAqDhFHK`
    - `trig_01Akq8wtDsTZefysuXn9en4L`
    - `trig_01PiFGp6KqiGc2c2X31FCVQX`
  - **The check task prompts contain `NBA_BOT_KEY` in plain text, so delete them**, after the
    key is saved or rotated.
  - Also disabled and unrelated to Actions: "Retry Oracle nba-bot server"
    (`trig_011yQvM9UDUWo6PmciGiznT6`), from an earlier attempt at an always-on Oracle VM.
- **Dashboard artifact** `5c4f5fd5-6636-4e31-ae3f-1f28878dd947`: **no longer updated by
  anything.** Only the Claude tasks wrote snapshots to it (`data/bot/snapshots/<id>`), and
  GitHub Actions can't write to it. The last snapshot is `20261213T023725Z`. The run log on the
  Actions page is now the status view. To revive the dashboard, something with artifact access
  would have to push `snapshot.json` to it, or the page would have to read status from the
  public repo instead.
