"""Runs the bot from short-lived cloud sessions (scheduled tasks) instead of a server.

  python cloud_run.py plan     read today's schedule, print the check times to schedule
  python cloud_run.py check    post any finished games; keep polling while a tracked game
                               is near its end (at most --max-minutes), then exit

State lives in this git repo: state.json (what was posted) and secrets.enc (the .env and
X tokens, encrypted with the key in NBA_BOT_KEY). Both are committed and pushed after
every cycle, so the next session picks up where this one stopped. A lock file in the repo
(run.lock, claimed with an atomic git push) stops two sessions posting at once.

Each command writes snapshot.json (a status summary for the dashboard) and prints its path.
"""
import argparse
import datetime as dt
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
ET = ZoneInfo('America/New_York')
LOCK = ROOT / 'run.lock'
SECRETS = ROOT / 'secrets.enc'
SNAPSHOT = ROOT / 'snapshot.json'
SECRET_FILES = ['.env']  # plus tokens/*.json
CHECK_OFFSETS_MIN = (115, 160, 215)  # after tip-off: usual finish, long game, overtime/backup
MERGE_WITHIN_MIN = 10
MAX_CHECKS = 8  # "NBA post check 1".."8" scheduled tasks
RUN_ID = f'{socket.gethostname()}-{uuid.uuid4().hex[:6]}'


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


# ---------- git ----------
def git(*args, check=True):
    r = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f'git {" ".join(args)} failed: {r.stderr.strip()[:400]}')
    return r


def pull():
    git('pull', '--rebase', '--quiet')


def commit_push(msg, paths):
    for p in paths:  # one at a time: a path that is gone (e.g. a released run.lock) must not stop the rest
        git('add', '-A', '--', p, check=False)
    if not git('diff', '--cached', '--quiet', check=False).returncode:
        return True  # nothing to commit
    git('commit', '-q', '-m', msg)
    for _ in range(4):
        if not git('push', '-q', check=False).returncode:
            return True
        if git('pull', '--rebase', '--quiet', check=False).returncode:
            git('rebase', '--abort', check=False)
            return False
    return False


# ---------- secrets ----------
def _fernet():
    from cryptography.fernet import Fernet
    key = os.environ.get('NBA_BOT_KEY')
    if not key:
        sys.exit('NBA_BOT_KEY is not set')
    return Fernet(key.encode())


def unlock_secrets():
    if not SECRETS.exists():
        sys.exit('secrets.enc missing')
    files = json.loads(_fernet().decrypt(SECRETS.read_bytes()))
    for name, text in files.items():
        p = ROOT / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(text)
        os.chmod(p, 0o600)


def lock_secrets():
    files = {n: (ROOT / n).read_text() for n in SECRET_FILES if (ROOT / n).exists()}
    for p in sorted((ROOT / 'tokens').glob('*.json')):
        files[f'tokens/{p.name}'] = p.read_text()
    new = json.dumps(files, sort_keys=True)
    if SECRETS.exists():
        try:
            if _fernet().decrypt(SECRETS.read_bytes()).decode() == new:
                return  # unchanged: keep the file as is so git sees no change
        except Exception:
            pass
    SECRETS.write_bytes(_fernet().encrypt(new.encode()))


def save_progress(msg):
    lock_secrets()
    ok = commit_push(msg, ['state.json', 'secrets.enc', 'run.lock'])
    if not ok:
        log('WARNING: could not push progress')
    return ok


# ---------- lock ----------
def claim_lock(wait_minutes):
    deadline = time.time() + wait_minutes * 60
    while True:
        pull()
        cur = json.loads(LOCK.read_text()) if LOCK.exists() else {}
        held = cur.get('holder') and cur['holder'] != RUN_ID and \
            dt.datetime.fromisoformat(cur['expires']) > now_utc()
        if not held:
            LOCK.write_text(json.dumps({'holder': RUN_ID, 'expires': (now_utc() + dt.timedelta(minutes=12)).isoformat()}))
            git('add', 'run.lock')
            git('commit', '-q', '-m', f'lock {RUN_ID}')
            if not git('push', '-q', check=False).returncode:
                return True
            git('reset', '-q', '--hard', 'HEAD~1')  # lost the race; look again
        if time.time() > deadline:
            return False
        log('another run holds the lock; waiting')
        time.sleep(45)


def extend_lock():
    if LOCK.exists():
        cur = json.loads(LOCK.read_text())
        if cur.get('holder') == RUN_ID and \
                dt.datetime.fromisoformat(cur['expires']) > now_utc() + dt.timedelta(minutes=6):
            return  # still plenty of time; skip the rewrite so long runs don't commit every minute
    LOCK.write_text(json.dumps({'holder': RUN_ID, 'expires': (now_utc() + dt.timedelta(minutes=12)).isoformat()}))


def release_lock():
    if LOCK.exists() and json.loads(LOCK.read_text()).get('holder') == RUN_ID:
        LOCK.unlink()
        git('rm', '-q', '--cached', 'run.lock', check=False)


# ---------- schedule ----------
def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def game_day(t=None):
    """US Eastern game date; games after midnight still count for the previous day."""
    return ((t or now_utc()).astimezone(ET) - dt.timedelta(hours=6)).date()


def scoreboard_full(day):
    import espn
    r = espn._session.get(f'{espn.BASE}/scoreboard', params={'dates': day.strftime('%Y%m%d')}, timeout=20)
    r.raise_for_status()
    out = []
    for e in r.json().get('events', []):
        comp = e['competitions'][0]
        st = comp['status']['type']
        cs = sorted(comp['competitors'], key=lambda c: c.get('homeAway') != 'away')
        name = st.get('name', '')
        status = ('postponed' if name in ('STATUS_POSTPONED', 'STATUS_CANCELED') else
                  'final' if st.get('completed') else
                  'scheduled' if st.get('state') == 'pre' else 'in_progress')
        score = '' if status == 'scheduled' else ' – '.join(
            f"{c['team']['abbreviation']} {c.get('score', '')}" for c in cs)
        out.append({'id': e['id'], 'matchup': f"{cs[0]['team']['abbreviation']} @ {cs[-1]['team']['abbreviation']}",
                    'detail': st.get('shortDetail', ''),
                    'sides': [{'abbr': c['team']['abbreviation'], 'score': c.get('score', '')} for c in cs],
                    'start': dt.datetime.fromisoformat(e['date'].replace('Z', '+00:00')),
                    'status': status, 'score': score,
                    'teams': [c['team']['abbreviation'] for c in cs]})
    return out


def config():
    return json.loads((ROOT / 'config.json').read_text())


def enabled(cfg):
    """Accounts that post. "paused": true in config.json stops all posting (gate, check and bot)."""
    if cfg.get('paused'):
        return {}
    return {k: v for k, v in cfg['accounts'].items() if v.get('enabled')}


def tracked(cfg, game_teams, accts):
    """Same rule as bot.tracked_accounts: post_all_games_to sends every game to one account."""
    allg = cfg.get('post_all_games_to')
    if allg and allg in accts:
        return [allg]
    return [t for t in game_teams if t in accts]


def load_state():
    p = ROOT / 'state.json'
    return json.loads(p.read_text()) if p.exists() else {'posts': {}, 'seen_final': {}}


def check_times(cfg, games, accts, state, after):
    times = []
    for g in games:
        teams = tracked(cfg, g['teams'], accts)
        if g['status'] == 'postponed' or not teams:
            continue
        if all(state['posts'].get(f"{g['id']}:{t}", {}).get('done') for t in teams):
            continue
        for m in CHECK_OFFSETS_MIN:
            t = g['start'] + dt.timedelta(minutes=m)
            if t > after:
                times.append(t)
    times.sort()
    # Merge nearby times; widen the merge window until the checks fit the scheduled-task
    # slots (max_checks), always keeping the very last time so the latest game is covered.
    limit = cfg.get('max_checks', MAX_CHECKS)
    window = MERGE_WITHIN_MIN
    while True:
        merged = []
        for t in times:
            if not merged or (t - merged[-1]) > dt.timedelta(minutes=window):
                merged.append(t)
        if times and merged[-1] != times[-1]:
            if len(merged) < limit:
                merged.append(times[-1])
            else:
                merged[-1] = times[-1]
        if len(merged) <= limit:
            return merged
        window += 10


def snapshot(kind, result, posted, errors, checks=None):
    cfg, state = config(), load_state()
    accts = enabled(cfg)
    day = game_day()
    games = []
    try:
        board = scoreboard_full(day)
    except Exception as e:
        board, result = [], f'{result} (schedule unavailable: {e})'
    for g in board:
        tracked_ = tracked(cfg, g['teams'], accts)
        posts = []
        for t in tracked_:
            rec = state['posts'].get(f"{g['id']}:{t}", {})
            handle = accts[t]['handle'].lstrip('@')
            st = 'posted' if rec.get('done') else 'partial' if rec.get('main') else \
                'failed' if rec.get('error') else 'waiting'
            posts.append({'account': t, 'state': st,
                          'url': f"https://x.com/{handle}/status/{rec['main']}" if rec.get('main') else '',
                          'posted_at': rec.get('posted_at', '')})
        games.append({'id': g['id'], 'matchup': g['matchup'], 'start': g['start'].isoformat().replace('+00:00', 'Z'),
                      'status': g['status'], 'score': g['score'], 'accounts': tracked_, 'posts': posts})
    if checks is None:
        checks = []
    snap = {'at': now_utc().replace(microsecond=0).isoformat().replace('+00:00', 'Z'),
            'kind': kind, 'result': result, 'posted': posted, 'errors': errors,
            'date': day.isoformat(), 'games': games,
            'checks': [{'at': c.isoformat().replace('+00:00', 'Z'), 'state': 'done' if c <= now_utc() else 'scheduled'}
                       for c in checks]}
    SNAPSHOT.write_text(json.dumps(snap, indent=1))
    print(f'SNAPSHOT_FILE={SNAPSHOT}')
    print(f'SNAPSHOT_ID={now_utc().strftime("%Y%m%dT%H%M%SZ")}')
    return snap


def stored_checks():
    p = ROOT / 'plan.json'
    if p.exists():
        d = json.loads(p.read_text())
        if d.get('date') == game_day().isoformat():
            return [dt.datetime.fromisoformat(c) for c in d['checks']]
    return []


# ---------- status page ----------
def _iso(t):
    return t.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def post_info(cfg, state, eid, team):
    rec = state['posts'].get(f'{eid}:{team}', {})
    handle = cfg['accounts'].get(team, {}).get('handle', team).lstrip('@')
    url = lambda pid: f'https://x.com/{handle}/status/{pid}' if pid else ''
    st = ('posted' if rec.get('done') else 'failed' if rec.get('error') else
          'partial' if rec.get('main') else 'waiting')
    return {'account': team, 'handle': handle, 'state': st, 'url': url(rec.get('main')),
            'replies': [url(rec[k]) for k in ('reply1', 'reply2') if rec.get(k)],
            'posted_at': rec.get('posted_at', ''), 'error': rec.get('error', ''),
            'error_at': rec.get('error_at', '')}


def cmd_status(a):
    """Writes the JSON the GitHub Pages status page reads. Needs no secrets."""
    cfg, state = config(), load_state()
    accts = enabled(cfg)
    day = game_day()
    boards = {}
    for i in range(7):  # today's games, plus names for recent posts
        try:
            boards[day - dt.timedelta(days=i)] = scoreboard_full(day - dt.timedelta(days=i))
        except Exception as e:
            log('scoreboard failed for', day - dt.timedelta(days=i), e)
    names = {g['id']: g['matchup'] for b in boards.values() for g in b}
    games = []
    for g in boards.get(day, []):
        games.append({'id': g['id'], 'matchup': g['matchup'], 'start': _iso(g['start']),
                      'status': g['status'], 'detail': g['detail'], 'score': g['score'],
                      'away': g['sides'][0], 'home': g['sides'][-1],
                      'posts': [post_info(cfg, state, g['id'], t) for t in tracked(cfg, g['teams'], accts)]})
    recent = []
    for key, rec in state['posts'].items():
        if not (rec.get('main') or rec.get('error')) or ':' not in key:
            continue
        eid, team = key.split(':', 1)
        info = post_info(cfg, state, eid, team)
        info.update(game_id=eid, matchup=rec.get('matchup') or names.get(eid) or f'Game {eid}')
        recent.append(info)
    recent.sort(key=lambda r: r['posted_at'] or r['error_at'] or '', reverse=True)
    tracked_posts = [p for g in games for p in g['posts']]
    connected = {k: v for k, v in cfg['accounts'].items() if v.get('enabled')}
    out = {'updated_at': _iso(now_utc()), 'game_day': day.isoformat(), 'paused': bool(cfg.get('paused')),
           'test_mode_account': cfg.get('post_all_games_to') if cfg.get('post_all_games_to') in accts else None,
           'accounts': [{'key': k, 'handle': v['handle'].lstrip('@'), 'name': v.get('name', k)} for k, v in connected.items()],
           'totals': {'games': len(games), 'tracked': len(tracked_posts),
                      'posted': sum(p['state'] == 'posted' for p in tracked_posts),
                      'failed': sum(p['state'] == 'failed' for p in tracked_posts)},
           'games': games, 'recent': recent[:60]}
    path = Path(a.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    log(f'wrote {path}: {len(games)} games, {len(recent)} posts')


# ---------- commands ----------
def cmd_plan(a):
    pull()
    cfg, state = config(), load_state()
    accts = enabled(cfg)
    day = game_day()
    games = scoreboard_full(day)
    checks = check_times(cfg, games, accts, state, now_utc() + dt.timedelta(minutes=3))
    keep = sorted(set(c for c in stored_checks() if c <= now_utc()) | set(checks))
    (ROOT / 'plan.json').write_text(json.dumps({'date': day.isoformat(),
                                                'checks': [c.isoformat() for c in keep]}, indent=1))
    commit_push(f'plan {day}', ['plan.json'])
    names = [g['matchup'] for g in games if tracked(cfg, g['teams'], accts)]
    result = (f"{len(names)} tracked game(s): {', '.join(names)}; {len(checks)} check(s) to schedule"
              if names else f"No tracked games on {day} ({', '.join(accts) or 'no accounts'} enabled)")
    log(result)
    print('CHECK_TIMES_UTC=' + json.dumps([c.strftime('%Y-%m-%dT%H:%M:00Z') for c in checks]))
    snapshot('plan', result, 0, 0, keep)


def pending_games(cfg, state, horizon_min):
    """Tracked, unposted games that are final or will reach their earliest finish time within horizon."""
    accts = enabled(cfg)
    now = now_utc()
    out = []
    day = game_day()
    for d in (day - dt.timedelta(days=1), day):
        for g in scoreboard_full(d):
            teams = tracked(cfg, g['teams'], accts)
            if not teams or g['status'] == 'postponed':
                continue
            if now - g['start'] > dt.timedelta(hours=cfg['max_game_age_hours'] + 3):
                continue
            if all(state['posts'].get(f"{g['id']}:{t}", {}).get('done') for t in teams):
                continue
            ready = g['start'] + dt.timedelta(minutes=cfg['earliest_finish_minutes'])
            if g['status'] == 'final' or ready <= now + dt.timedelta(minutes=horizon_min):
                out.append(g)
    return out


def cmd_check(a):
    if not claim_lock(wait_minutes=a.max_minutes):
        log('lock still held; another run is handling it')
        snapshot('check', 'Skipped: another run was already posting', 0, 0, stored_checks())
        return
    unlock_secrets()
    if os.path.exists('/usr/bin/google-chrome') and not os.environ.get('CHROME_PATH'):
        os.environ['CHROME_PATH'] = '/usr/bin/google-chrome'
    sys.path.insert(0, str(ROOT))
    import logging
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    import bot
    cfg = bot.CONFIG
    start = time.time()
    renderer = None
    xaccounts = {}
    posted_before = sum(1 for r in load_state()['posts'].values() if r.get('done'))
    errors = 0
    try:
        while True:
            state = bot.load_state()
            left = a.max_minutes - (time.time() - start) / 60
            pend = pending_games(cfg, state, horizon_min=max(0, left - 3))
            if not pend:
                log('nothing pending')
                break
            log('pending: ' + ', '.join(f"{g['matchup']} ({g['status']})" for g in pend))
            if any(g['status'] == 'final' for g in pend):
                if renderer is None:
                    from render import Renderer
                    renderer = Renderer()
                try:
                    bot.run_once(renderer, state, a.dry_run, xaccounts)
                except Exception as e:
                    errors += 1
                    log('cycle error:', e)
            extend_lock()
            save_progress('progress')
            if left < cfg['poll_seconds'] / 60 + 1:
                log('time window used up; a later check will continue')
                break
            time.sleep(cfg['poll_seconds'])
    finally:
        if renderer:
            renderer.close()
        release_lock()
        save_progress('check done')
    state = load_state()
    posted = sum(1 for r in state['posts'].values() if r.get('done')) - posted_before
    still = []
    try:
        still = [g['matchup'] for g in pending_games(cfg, state, 0)]
    except Exception:
        pass
    result = (f'Posted {posted} thread(s)' if posted else 'Nothing new to post') + \
             (f'; still waiting on {", ".join(still)}' if still else '') + \
             (f'; {errors} error(s), see run output' if errors else '')
    log(result)
    snapshot('check', result, posted, errors, stored_checks())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['plan', 'check', 'status', 'lock-secrets', 'unlock-secrets'])
    ap.add_argument('--out', default='site/status.json', help='status: where to write the JSON')
    ap.add_argument('--max-minutes', type=float, default=35)
    ap.add_argument('--dry-run', action='store_true', help='render but never post (testing)')
    a = ap.parse_args()
    if a.cmd == 'plan':
        cmd_plan(a)
    elif a.cmd == 'check':
        cmd_check(a)
    elif a.cmd == 'status':
        cmd_status(a)
    elif a.cmd == 'lock-secrets':
        lock_secrets()
        print('wrote secrets.enc')
    else:
        unlock_secrets()
        print('restored .env and tokens/')


if __name__ == '__main__':
    main()
