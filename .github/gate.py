"""Cheap pre-check for the GitHub Actions workflow, so the full bot only runs when there is
something to post.

For every tracked, unposted game it reads ESPN's live status (period and game clock) and
estimates the real minutes left. Then:
  - a game is final              -> due=true at once
  - a game should end before the
    next scheduled run           -> keep watching (one ESPN call a minute) until it is final,
                                    then due=true; give up after the watch cap
  - otherwise                    -> due=false right away (the run costs about a minute)

Long mode (GATE_MODE=long, used when the repo is public and minutes are free): due=true as
soon as any tracked, unposted game is final, under way, or tips off within LEAD_MIN; the post
step then stays on for hours and posts every game as it settles.

Writes due=true/false to $GITHUB_OUTPUT. Needs only `requests`; never touches secrets or git.
"""
import datetime as dt
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import cloud_run  # noqa: E402
import espn  # noqa: E402

REAL_MIN_PER_GAME_MIN = 2.3  # stoppages, fouls, timeouts
HALFTIME_MIN = 15
QUARTER_BREAK_MIN = 2.5
END_BUFFER_MIN = 4           # the last minutes run slowest; replay reviews
POLL_SECONDS = 60
WATCH_MARGIN_MIN = 3         # start watching when the end is within the gap + this
WATCH_EXTRA_MIN = 10         # stay this long past the next run before handing over
LEAD_MIN = 35                # long mode: start this long before the first tip-off


def gap_to_next_run(now):
    """Minutes until the next run. cron-job.org starts the workflow every 15 minutes during game
    hours (12:07 PM - 2:52 AM ET); keep this in step if that schedule changes."""
    return 15


def live_games():
    cfg, state = cloud_run.config(), cloud_run.load_state()
    accts = cloud_run.enabled(cfg)
    now = cloud_run.now_utc()
    day = cloud_run.game_day()
    out = []
    for d in (day - dt.timedelta(days=1), day):
        r = espn._session.get(f'{espn.BASE}/scoreboard', params={'dates': d.strftime('%Y%m%d')}, timeout=20)
        r.raise_for_status()
        for e in r.json().get('events', []):
            comp = e['competitions'][0]
            st = comp['status']
            teams = [c['team']['abbreviation'] for c in comp['competitors']]
            tr = cloud_run.tracked(cfg, teams, accts)
            start = dt.datetime.fromisoformat(e['date'].replace('Z', '+00:00'))
            if not tr or st['type'].get('name') in ('STATUS_POSTPONED', 'STATUS_CANCELED'):
                continue
            if now - start > dt.timedelta(hours=cfg['max_game_age_hours'] + 3):
                continue
            if all(state['posts'].get(f"{e['id']}:{t}", {}).get('done') for t in tr):
                continue
            out.append({'matchup': e.get('shortName', ''), 'state': st['type'].get('state'),
                        'final': bool(st['type'].get('completed')),
                        'period': int(st.get('period') or 0), 'clock': float(st.get('clock') or 0),
                        'start': start})
    return out


def minutes_left(g, now):
    """Rough real-time minutes until the game ends."""
    if g['final']:
        return 0
    if g['state'] == 'pre':
        return max(0, (g['start'] - now).total_seconds() / 60) + 48 * REAL_MIN_PER_GAME_MIN + HALFTIME_MIN + 2 * QUARTER_BREAK_MIN
    p, clock = g['period'], g['clock'] / 60
    game_left = (4 - p) * 12 + clock if p <= 4 else clock
    real = game_left * REAL_MIN_PER_GAME_MIN + END_BUFFER_MIN
    if p <= 2:
        real += HALFTIME_MIN
    real += QUARTER_BREAK_MIN * ((p <= 1) + (p <= 3))
    return real


def describe(g, now):
    if g['final']:
        return f"{g['matchup']}: final"
    if g['state'] == 'pre':
        return f"{g['matchup']}: not started"
    q = f"Q{g['period']}" if g['period'] <= 4 else f"OT{g['period'] - 4}"
    return f"{g['matchup']}: {q} {int(g['clock'] // 60)}:{int(g['clock'] % 60):02d}, ~{minutes_left(g, now):.0f} min left"


def decide_long():
    now = cloud_run.now_utc()
    games = live_games()
    for g in games:
        print(describe(g, now))
    if not games:
        print('no tracked, unposted games')
        return False
    first = min(g['start'] for g in games)
    if any(g['state'] != 'pre' or g['final'] for g in games) or first <= now + dt.timedelta(minutes=LEAD_MIN):
        print('games under way or about to start; staying on to post them all')
        return True
    print(f"first tip-off {first:%H:%M} UTC; a later run starts the watch")
    return False


def decide():
    now = cloud_run.now_utc()
    gap = gap_to_next_run(now)
    games = live_games()
    for g in games:
        print(describe(g, now))
    if not games:
        print('no tracked, unposted games')
        return False
    if any(g['final'] for g in games):
        return True
    soonest = min(minutes_left(g, now) for g in games)
    if soonest > gap + WATCH_MARGIN_MIN:
        print(f'nearest finish ~{soonest:.0f} min away; next run in {gap} min handles it')
        return False
    cap = time.time() + (gap + WATCH_EXTRA_MIN) * 60
    print(f'a game should end in ~{soonest:.0f} min; watching every {POLL_SECONDS}s')
    while time.time() < cap:
        time.sleep(POLL_SECONDS)
        try:
            games = live_games()
        except Exception as e:
            print('scoreboard error:', e)
            continue
        if any(g['final'] for g in games):
            for g in games:
                print(describe(g, cloud_run.now_utc()))
            return True
    print('not final yet; the next run will keep watching')
    return False


def main():
    try:
        due = decide_long() if os.environ.get('GATE_MODE') == 'long' else decide()
    except Exception as e:  # ESPN hiccup: let the full check try; it retries on its own
        print('scoreboard error:', e)
        due = True
    out = os.environ.get('GITHUB_OUTPUT')
    if out:
        with open(out, 'a') as f:
            f.write(f"due={'true' if due else 'false'}\n")
    print('due =', due)


if __name__ == '__main__':
    main()
