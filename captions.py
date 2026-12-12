"""Caption writing. Template-based (no AI), so stats are always exactly the box score's."""
import hashlib
from graphics.matchup import TEAMS

NICK_WORDS = {'POR': 2}  # "Trail Blazers" is two words


def nickname(ab):
    name = TEAMS[ab][3]
    n = NICK_WORDS.get(ab, 1)
    return ' '.join(name.split()[-n:])


def city(ab):
    name = TEAMS[ab][3]
    c = ' '.join(name.split()[:-NICK_WORDS.get(ab, 1)])
    return {'Los Angeles': 'LA'}.get(c, c)


def _pick(options, seed):
    h = int(hashlib.sha256(seed.encode()).hexdigest(), 16)
    return options[h % len(options)]


def _game_facts(d, account):
    comp = d['header']['competitions'][0]
    by = {c['team']['abbreviation']: c for c in comp['competitors']}
    opp = [t for t in by if t != account][0]
    me, them = int(by[account]['score']), int(by[opp]['score'])
    home = by[account]['homeAway'] == 'home'
    period = comp['status'].get('period', 4)
    ot = '' if period <= 4 else (' in OT' if period == 5 else f' in {period - 4}OT')
    # top scorer for the posting team
    top = None
    for t in d['boxscore']['players']:
        if t['team']['abbreviation'] != account:
            continue
        s = t['statistics'][0]
        L = s['labels']
        for a in s['athletes']:
            if a.get('didNotPlay') or not a.get('stats'):
                continue
            st = dict(zip(L, a['stats']))
            cand = (int(st['PTS']), int(st['REB']) + int(st['AST']), a['athlete']['displayName'], int(st['REB']), int(st['AST']))
            if top is None or cand[:2] > top[:2]:
                top = cand
    return dict(opp=opp, me=me, them=them, home=home, ot=ot, top=top, won=me > them)


def captions(d, account, event_id):
    """Returns (main_post, own_box_reply, opp_box_reply)."""
    f = _game_facts(d, account)
    us, them_n = nickname(account), nickname(f['opp'])
    score = f"{max(f['me'], f['them'])}–{min(f['me'], f['them'])}"
    where = 'at home' if f['home'] else f"in {city(f['opp'])}"
    seed = f'{event_id}:{account}'
    if f['won']:
        lead = _pick([
            f"{us} beat the {them_n} {score} {where}{f['ot']}.",
            f"{us} win {where}{f['ot']}, {score} over the {them_n}.",
            f"Final: {us} {f['me']}, {them_n} {f['them']}{f['ot']}.",
        ], seed)
    else:
        lead = _pick([
            f"{us} fall to the {them_n} {score} {where}{f['ot']}.",
            f"{us} lose {score} to the {them_n} {where}{f['ot']}.",
            f"Final: {them_n} {f['them']}, {us} {f['me']}{f['ot']}.",
        ], seed)
    pts, _, name, reb, ast = f['top']
    line = f"{name}: {pts} PTS, {reb} REB, {ast} AST."
    main = f"{lead}\n\n{line}\n\nBox scores ⬇️"
    own = f"{us} box score 📊"
    opp = f"{them_n} box score"
    return main, own, opp
