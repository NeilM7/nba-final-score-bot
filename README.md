# NBA final-score graphics bot

After every NBA game, this posts a thread to each enabled team's X account:

1. **Main post:** the matchup card (that account's team shown first) + caption ending in "Box scores ⬇️"
2. **Reply:** the team's own box score (full team colors)
3. **Reply:** the opponent's box score (gray "opponent" style)

Every image carries the account's handle, and captions are written from that team's side, so no two accounts post identical content.

## What's in here

| File | What it does |
|---|---|
| `bot.py` | Watches ESPN for finished games, waits for stats to settle, renders, posts |
| `connect_account.py` | One-time connection of each X account to your app |
| `config.json` | Handles, which accounts are on, test mode, posting mode |
| `graphics/` | The matchup and box score templates |
| `captions.py` | Caption wording (filled from the box score, never made up) |
| `xclient.py` | X API: tokens, image upload, posting, account check |
| `nba-bot.service` | Keeps the bot running on a Linux server |

## Safety built in

- **Right-account check.** Before posting, the bot asks X which account the tokens belong to. If it isn't the handle in `config.json`, it refuses to post.
- **No double posts.** Each step of each thread is recorded in `state.json` as it happens. If the bot crashes mid-thread, it picks up with the next missing reply.
- **Stat corrections.** It waits until a game has been final for `settle_minutes` (default 3) *and* the box score has stopped changing.
- **Test mode is the default.** `"dry_run": true` renders everything to `out/` without posting.
- **One failure doesn't stop the rest.** If one account errors, the others still post.

---

## Setup

### 1. Create the X developer app (once)

1. Go to the X developer console (developer.x.com), sign in with your **personal** account, and create a project and app.
2. Under **User authentication settings**:
   - App permissions: **Read and write**
   - Type of app: **Web App, Automated App or Bot** (a confidential client)
   - Callback URI: `http://127.0.0.1:8765/callback`
   - Website URL: `https://neilm7.com`
3. Copy the **OAuth 2.0 Client ID and Client Secret**. Keep the secret private.
4. Add credits in the billing section. New accounts can earn free starting credit; see "free credit incentives" in the console.

### 2. Install (on the computer or server that will run it)

```bash
python3 -m pip install -r requirements.txt
python3 -m playwright install --with-deps chromium
export X_CLIENT_ID="...your client id..."
export X_CLIENT_SECRET="...your client secret..."
```

### 3. Set up each team account

For each team account (start with a few, not all 30 at once):

1. Create the X account using its address from `config.json` (e.g. `lakers@neilm7.com`).
2. In its settings, turn on the **Automated** label (linked to your personal account) and mark it as a fan account in the name or bio.
3. Put its handle in `config.json` (replace `REPLACE_lakers_handle`).
4. Log in to that account in your browser, then run:
   ```bash
   python3 connect_account.py LAL
   ```
   Open the link it prints and approve.
   - On your own computer it finishes automatically.
   - On a server, your browser lands on a page that won't load. That's expected: copy the full address from the address bar and paste it into the terminal.
5. Set `"enabled": true` for that team in `config.json`.

Team keys are ESPN's abbreviations: `GS` (Warriors), `NO` (Pelicans), `NY` (Knicks), `SA` (Spurs), `UTAH` (Jazz), `WSH` (Wizards); the rest are the usual three letters.

### 4. Test, then go live

```bash
python3 bot.py --event 401937115 --dry-run   # render one past game for every team in it; look in out/
python3 bot.py --once                         # one check for finished games (dry run while config says so)
```

When the test output looks right, set `"dry_run": false` in `config.json`.

To try one real post first, run `python3 bot.py --event <ESPN game id> --live` with a single account enabled.

### 5. Keep it running (free server)

Any always-on Linux machine works. An **Oracle Cloud "Always Free"** VM (Ubuntu) is one free option.

```bash
sudo mkdir -p /opt/nba-bot && sudo cp -r . /opt/nba-bot && cd /opt/nba-bot
sudo tee /etc/nba-bot.env >/dev/null <<'EOF'
X_CLIENT_ID=...
X_CLIENT_SECRET=...
EOF
sudo chmod 600 /etc/nba-bot.env
sudo cp nba-bot.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now nba-bot
journalctl -u nba-bot -f        # watch it
```

## Settings (`config.json`)

| Setting | Meaning |
|---|---|
| `mode` | `full_thread` (card + 2 box score replies) or `main_only` (card only, 1/3 the API cost) |
| `dry_run` | `true` = never post |
| `poll_seconds` | How often to check for finished games (120) |
| `settle_minutes` | Minutes a game must stay final with unchanged stats before posting (8) |
| `seconds_between_accounts` | Gap between accounts posting the same game (20) |

## Costs

Posting is about $0.015 per post (no links in posts keeps it at that rate). Full threads are 3 posts per team per game. Roughly: 10 accounts ≈ $37/season, 30 accounts ≈ $110/season, or a third of that with `main_only`.

## Notes

- Data comes from ESPN's public but unofficial feed. If ESPN changes it, the bot logs errors instead of posting. For a commercial project, consider a licensed feed.
- If an account's connection breaks (password change, revoked app), the log shows `FAILED ... Token request failed`. Run `connect_account.py` for that team again.
- `tokens/` holds the account keys. Never share or commit that folder.
