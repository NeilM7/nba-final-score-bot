# NBA final-score graphics bot

After every NBA game, this posts a thread to each enabled team's X account:

1. **Main post:** the matchup card (that account's team shown first) + a caption ending in "Box scores ⬇️"
2. **Reply:** the team's own box score (full team colors)
3. **Reply:** the opponent's box score (gray "opponent" style)

Every image carries the account's handle, and captions are written from that team's side, so no two accounts post identical content. Box scores highlight only standout stats (see `graphics/box.py`).

**Status page:** https://neilm7.github.io/nba-final-score-bot/ shows tonight's games, live scores, and whether each thread has posted, with links to the posts and any errors.

## How it runs

Nothing to keep running on your own computer or server.

```
cron-job.org (every 15 min, 12:07 PM – 2:52 AM ET)
   └─ calls GitHub's "run workflow" API
        └─ GitHub Actions: .github/workflows/post-check.yml
             ├─ check      gate.py: is a tracked game final or about to end?
             │               no  → stop within seconds
             │               yes → cloud_run.py check: wait for stats to settle, render, post
             │                     state.json + secrets.enc committed back to the repo
             └─ dashboard  cloud_run.py status → GitHub Pages status page
```

- **Why cron-job.org?** GitHub's own `schedule:` trigger never fired for this repo, so an outside service starts the workflow instead. The cron-job.org job is named "NBA post check". It sends `POST https://api.github.com/repos/NeilM7/nba-final-score-bot/actions/workflows/post-check.yml/dispatches` with body `{"ref":"main"}`, plus a fine-grained GitHub token (Actions read/write on this repo only; expires Dec 12, 2027).
- **Long runs.** The repo is public, so Actions minutes are free. A run that finds games under way stays on for up to 5.5 hours and posts each game as it settles. Only one check runs at a time. If the repo went private, runs would be short (25 minutes) to stay inside the free minutes.
- **Run it by hand:** Actions › NBA post check › Run workflow.
- **ESPN** is the data source. It blocks many cloud servers, but GitHub's runners currently get through.

## Secrets

| Secret | Where it lives |
|---|---|
| X app client ID + secret, and every account's X tokens | Only inside `secrets.enc`, encrypted (Fernet). `.env` and `tokens/` are never committed. |
| `NBA_BOT_KEY`, the key that opens `secrets.enc` | GitHub › Settings › Secrets and variables › Actions, plus your password manager. Last changed Dec 13, 2026. |
| GitHub token for cron-job.org | Only in the cron-job.org job's Authorization header. |

Runs re-encrypt `secrets.enc` whenever X refreshes a token. If the X login stops working, the status page shows the thread as **Failed** with the error.

To work with the secrets locally (e.g. to connect a team), set `NBA_BOT_KEY` and run `python cloud_run.py unlock-secrets`. That restores `.env` and `tokens/`. `lock-secrets` re-encrypts them.

**Changing the key:** while holding the repo lock, decrypt with the old key, then re-encrypt with the new one and commit `secrets.enc`. Then update the GitHub secret right away.

## Safety built in

- **Right-account check.** Before posting, the bot asks X which account the tokens belong to. If it isn't the handle in `config.json`, it refuses to post.
- **No double posts.** Each step of each thread is recorded in `state.json` as it happens. If a run stops mid-thread, the next one picks up with the next missing reply. A lock file (`run.lock`, claimed with an atomic git push) stops two runs posting at once.
- **Stat corrections.** It waits until a game has been final for `settle_minutes` *and* the box score has stopped changing.
- **One failure doesn't stop the rest.** If one account errors, the others still post, and the error is saved for the status page.

## Connecting a team account

1. Create the X account with its address from `config.json` (e.g. `celtics@neilm7.com`).
2. In its settings, turn on the **Automated** label (linked to your personal account), and mark it as a fan account in the name or bio.
3. Set its `handle` in `config.json`.
4. With `NBA_BOT_KEY` set: `python cloud_run.py unlock-secrets`, then `python connect_account.py BOS --url`.
5. Logged in to X as that account, open the printed link and approve. Your browser lands on a `127.0.0.1:8765/callback?...` address that won't load. Copy that whole address.
6. `python connect_account.py BOS --finish '<that address>'`. The code expires within minutes.
7. Save under the repo lock, so a running check can't overwrite `secrets.enc`. See `HANDOFF.md` §3 for the exact snippet. Then set `"enabled": true` for the team and commit `config.json` and `secrets.enc`.

On your own computer, `python connect_account.py BOS` (one step) catches the redirect automatically. You still need step 7.

Team keys are ESPN's abbreviations: `GS` (Warriors), `NO` (Pelicans), `NY` (Knicks), `SA` (Spurs), `UTAH` (Jazz), `WSH` (Wizards). The rest are the usual three letters.

## Settings (`config.json`)

| Setting | Meaning |
|---|---|
| `post_all_games_to` | Test mode. Set to a team key (e.g. `"LAL"`) and that one account posts every game. `null` = each account posts only its own team's games. |
| `mode` | `full_thread` (card + 2 box score replies) or `main_only` (card only, a third of the API cost) |
| `dry_run` | `true` = never post |
| `settle_minutes` | Minutes a game must stay final with unchanged stats before posting (3) |
| `poll_seconds` | How often a running check looks again (60) |
| `seconds_between_accounts` | Gap between accounts posting the same game (20) |

## Files

| File | What it does |
|---|---|
| `cloud_run.py` | Entry point for Actions: `check` (post), `status` (status page data), `lock-secrets` / `unlock-secrets` |
| `.github/gate.py` | Cheap pre-check, so the full bot only runs when a game is ending |
| `.github/workflows/post-check.yml` | The workflow: check job + dashboard job |
| `dashboard/index.html` | The status page (reads `status.json`, published next to it) |
| `bot.py` | Finds finished games, waits for stats to settle, renders, posts |
| `graphics/` | Matchup card and box score templates |
| `captions.py` | Caption wording (filled from the box score, never made up) |
| `xclient.py` | X API: tokens, image upload, posting, account check |
| `connect_account.py` | Connects an X account to the app |
| `state.json` | What has been posted (tweet IDs, times, errors) |
| `HANDOFF.md` | Detailed notes from the GitHub Actions setup |

Testing locally: `python bot.py --event <ESPN game id> --dry-run` renders every image for one game into `out/` without posting.

## Costs

- **X API:** about $0.015 per post (no links in posts keeps it at that rate). A full thread is 3 posts per account per game. When both teams in a game have accounts, that's 6 posts, about $0.09. All 30 teams for a regular season come to roughly $110, or a third of that with `main_only`.
- **GitHub Actions and Pages:** free while the repo is public.
- **cron-job.org:** free.

## Notes

- ESPN's feed is public but unofficial. If it changes, the bot logs errors instead of posting.
- If an account's connection breaks (password change, revoked app), its threads show **Failed** on the status page. Connect that team again.
- This repo uses SHA-256 git objects. Some tools, like `actions/checkout`, can't fetch it, which is why the workflow clones with plain git.
