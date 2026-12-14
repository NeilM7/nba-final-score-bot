"""Watches for finished NBA games and posts graphics to each enabled team account.

  python bot.py                 run forever (uses config.json; dry_run there decides posting)
  python bot.py --once          check once and exit
  python bot.py --dry-run       never post, just render to out/
  python bot.py --event ID      process one specific ESPN game now (ignores age/settle checks)
  python bot.py --live          post for real even if config says dry_run (be sure!)
"""
import argparse
import datetime as dt
import json
import logging
import time
import traceback
from pathlib import Path

import espn
from captions import captions
from render import Renderer

ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / 'config.json').read_text())
STATE_FILE = ROOT / 'state.json'
log = logging.getLogger('bot')


# --- state: what has been posted, step by step, so restarts never double-post ---
def load_state():
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {'posts': {}, 'seen_final': {}}


def save_state(s):
    tmp = STATE_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(s, indent=2))
    tmp.replace(STATE_FILE)


def enabled_accounts():
    if CONFIG.get('paused'):  # "paused": true in config.json stops all posting
        return {}
    return {k: v for k, v in CONFIG['accounts'].items() if v.get('enabled')}


def tracked_accounts(game_teams, accts):
    """Account keys that post a game. With post_all_games_to set (testing), that one enabled
    account posts every game; otherwise each enabled team posts its own games."""
    allg = CONFIG.get('post_all_games_to')
    if allg and allg in accts:
        return [allg]
    return [t for t in game_teams if t in accts]


def perspective(d, account):
    """The team a thread is written from: the account's own team if it played, else the winner."""
    cs = d['header']['competitions'][0]['competitors']
    abbrs = [c['team']['abbreviation'] for c in cs]
    if account in abbrs:
        return account
    return max(cs, key=lambda c: int(c.get('score') or 0))['team']['abbreviation']


def candidate_games(now):
    """Finished games from today and yesterday (US Eastern dates) involving an enabled account."""
    accts = enabled_accounts()
    today = (now - dt.timedelta(hours=5)).date()
    out = []
    for day in (today - dt.timedelta(days=1), today):
        for g in espn.scoreboard(day):
            start = dt.datetime.fromisoformat(g['start'].replace('Z', '+00:00'))
            if not g['completed'] or now - start > dt.timedelta(hours=CONFIG['max_game_age_hours'] + 3):
                continue
            teams = tracked_accounts(g['teams'], accts)
            if teams:
                out.append((g, teams))
    return out


def next_wait(state, now):
    """Seconds to sleep before the next check, based on today's schedule.

    Polls every poll_seconds only once a relevant game could be ending (tip-off +
    earliest_finish_minutes) or is final but not yet posted. Otherwise sleeps until
    the earliest such moment, re-checking the schedule at least every
    schedule_refresh_minutes (for postponements and time changes)."""
    accts = enabled_accounts()
    if not accts:
        return CONFIG['schedule_refresh_minutes'] * 60
    today = (now - dt.timedelta(hours=5)).date()
    earliest = CONFIG['earliest_finish_minutes']
    wake = None
    for day in (today - dt.timedelta(days=1), today):
        for g in espn.scoreboard(day):
            teams = tracked_accounts(g['teams'], accts)
            if not teams or g['status'] in ('STATUS_POSTPONED', 'STATUS_CANCELED'):
                continue
            start = dt.datetime.fromisoformat(g['start'].replace('Z', '+00:00'))
            if now - start > dt.timedelta(hours=CONFIG['max_game_age_hours'] + 3):
                continue
            if g['completed'] and all(state['posts'].get(f"{g['id']}:{t}", {}).get('done') for t in teams):
                continue
            ready_at = start + dt.timedelta(minutes=earliest)
            if g['completed'] or now >= ready_at:
                return CONFIG['poll_seconds']
            wake = ready_at if wake is None else min(wake, ready_at)
    cap = CONFIG['schedule_refresh_minutes'] * 60
    if wake is None:
        return cap
    return max(CONFIG['poll_seconds'], min(cap, (wake - now).total_seconds()))


def settled(state, eid, d, now):
    """True once the game has been final for settle_minutes and the box score stopped changing."""
    fp = espn.box_fingerprint(d)
    rec = state['seen_final'].get(eid)
    if rec is None or rec['fp'] != fp:
        state['seen_final'][eid] = {'since': now.isoformat(), 'fp': fp}
        save_state(state)
        return False
    since = dt.datetime.fromisoformat(rec['since'])
    return now - since >= dt.timedelta(minutes=CONFIG['settle_minutes'])


def process_account(renderer, state, eid, d, team, dry_run, xaccounts):
    acct = CONFIG['accounts'][team]
    key = f'{eid}:{team}'
    rec = state['posts'].setdefault(key, {})
    if rec.get('done') or (dry_run and rec.get('dry_run_rendered')):
        return
    rec.setdefault('matchup', matchup(d))
    outdir = ROOT / 'out' / eid / team
    view = perspective(d, team)
    files = renderer.render_account_set(d, view, '@' + acct['handle'].lstrip('@'), outdir)
    main, own_txt, opp_txt = captions(d, view, eid)
    (outdir / 'captions.txt').write_text(f'MAIN:\n{main}\n\nREPLY 1:\n{own_txt}\n\nREPLY 2:\n{opp_txt}\n')

    steps = [('main', main, files['matchup'])]
    if CONFIG['mode'] == 'full_thread':
        steps += [('reply1', own_txt, files['own_box']), ('reply2', opp_txt, files['opp_box'])]

    if dry_run:
        log.info('[dry run] %s %s -> %s', eid, team, outdir)
        rec['dry_run_rendered'] = True
        save_state(state)
        return

    from xclient import XAccount
    if team not in xaccounts:
        xaccounts[team] = XAccount(team, acct['handle'])
    x = xaccounts[team]
    x.verify()  # refuses to post if the tokens belong to a different handle

    prev = rec.get('main')
    for name, text, img in steps:
        if rec.get(name):  # already posted before a restart
            prev = rec[name]
            continue
        media_id = x.upload_image(img)
        pid = x.post(text, media_id=media_id, reply_to=prev if name != 'main' else None)
        rec[name] = pid
        save_state(state)
        log.info('posted %s %s %s -> %s', eid, team, name, pid)
        prev = rec['main'] if name == 'main' else pid
        time.sleep(CONFIG['seconds_between_posts'])
    rec['done'] = True
    rec['posted_at'] = _now_iso()
    rec.pop('error', None)
    rec.pop('error_at', None)
    save_state(state)


def _now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def matchup(d):
    """'AWAY @ HOME' from an ESPN summary, for the status page."""
    cs = d['header']['competitions'][0]['competitors']
    by = {c.get('homeAway'): c['team']['abbreviation'] for c in cs}
    return f"{by.get('away', '?')} @ {by.get('home', '?')}"


def run_once(renderer, state, dry_run, xaccounts, only_event=None):
    now = dt.datetime.now(dt.timezone.utc)
    if only_event:
        d = espn.summary(only_event)
        teams = [c['team']['abbreviation'] for c in d['header']['competitions'][0]['competitors']]
        pool = CONFIG['accounts'] if dry_run and not CONFIG.get('post_all_games_to') else enabled_accounts()
        targets = [(only_event, d, tracked_accounts(teams, pool))]
    else:
        targets = []
        for g, teams in candidate_games(now):
            pending = [t for t in teams if not state['posts'].get(f"{g['id']}:{t}", {}).get('done')]
            if not pending:
                continue
            d = espn.summary(g['id'])
            if not espn.is_final(d) or not settled(state, g['id'], d, now):
                log.info('waiting for %s (%s) to settle', g['short'], g['id'])
                continue
            targets.append((g['id'], d, pending))
    for eid, d, teams in targets:
        for i, team in enumerate(teams):
            try:
                process_account(renderer, state, eid, d, team, dry_run, xaccounts)
            except Exception as e:  # one account failing must not block the others
                log.error('FAILED %s %s: %s', eid, team, e)
                log.debug(traceback.format_exc())
                rec = state['posts'].setdefault(f'{eid}:{team}', {})
                rec['error'] = str(e)[:300]  # shown on the status page; cleared once the thread posts
                rec['error_at'] = _now_iso()
                save_state(state)
            if i < len(teams) - 1 and not dry_run:
                time.sleep(CONFIG['seconds_between_accounts'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--live', action='store_true')
    ap.add_argument('--event')
    a = ap.parse_args()
    dry_run = a.dry_run or (CONFIG.get('dry_run', True) and not a.live)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s',
                        handlers=[logging.StreamHandler(), logging.FileHandler(ROOT / 'bot.log')])
    log.info('starting (%s, mode=%s, accounts=%s)', 'DRY RUN' if dry_run else 'LIVE',
             CONFIG['mode'], ','.join(enabled_accounts()) or 'none enabled')
    renderer = Renderer()
    state = load_state()
    xaccounts = {}
    try:
        while True:
            try:
                run_once(renderer, state, dry_run, xaccounts, a.event)
            except Exception as e:
                log.error('cycle error: %s', e)
            if a.once or a.event:
                break
            try:
                wait = next_wait(state, dt.datetime.now(dt.timezone.utc))
            except Exception as e:
                log.error('schedule check failed: %s', e)
                wait = CONFIG['poll_seconds']
            if wait > CONFIG['poll_seconds']:
                log.info('no games finishing soon; next check in %d min', wait // 60)
            time.sleep(wait)
    finally:
        renderer.close()


if __name__ == '__main__':
    main()
