"""Matchup card template. Usage: python3 matchup_template.py <ESPN_EVENT_ID> [out.png]"""
import json, sys, html, subprocess, datetime
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright

# primary, secondary, display abbreviation, full name
TEAMS = {
 'ATL': ('#E03A3E', '#C1D32F', 'ATL', 'Atlanta Hawks'),
 'BOS': ('#007A33', '#BA9653', 'BOS', 'Boston Celtics'),
 'BKN': ('#000000', '#FFFFFF', 'BKN', 'Brooklyn Nets'),
 'CHA': ('#1D1160', '#00788C', 'CHA', 'Charlotte Hornets'),
 'CHI': ('#CE1141', '#000000', 'CHI', 'Chicago Bulls'),
 'CLE': ('#860038', '#FDBB30', 'CLE', 'Cleveland Cavaliers'),
 'DAL': ('#00538C', '#B8C4CA', 'DAL', 'Dallas Mavericks'),
 'DEN': ('#0E2240', '#FEC524', 'DEN', 'Denver Nuggets'),
 'DET': ('#C8102E', '#1D42BA', 'DET', 'Detroit Pistons'),
 'GS':  ('#1D428A', '#FFC72C', 'GSW', 'Golden State Warriors'),
 'HOU': ('#CE1141', '#C4CED4', 'HOU', 'Houston Rockets'),
 'IND': ('#002D62', '#FDBB30', 'IND', 'Indiana Pacers'),
 'LAC': ('#C8102E', '#1D428A', 'LAC', 'LA Clippers'),
 'LAL': ('#552583', '#FDB927', 'LAL', 'Los Angeles Lakers'),
 'MEM': ('#5D76A9', '#12173F', 'MEM', 'Memphis Grizzlies'),
 'MIA': ('#98002E', '#F9A01B', 'MIA', 'Miami Heat'),
 'MIL': ('#00471B', '#EEE1C6', 'MIL', 'Milwaukee Bucks'),
 'MIN': ('#0C2340', '#236192', 'MIN', 'Minnesota Timberwolves'),
 'NO':  ('#0C2340', '#C8102E', 'NOP', 'New Orleans Pelicans'),
 'NY':  ('#006BB6', '#F58426', 'NYK', 'New York Knicks'),
 'OKC': ('#007AC1', '#EF3B24', 'OKC', 'Oklahoma City Thunder'),
 'ORL': ('#0077C0', '#C4CED4', 'ORL', 'Orlando Magic'),
 'PHI': ('#006BB6', '#ED174C', 'PHI', 'Philadelphia 76ers'),
 'PHX': ('#1D1160', '#E56020', 'PHX', 'Phoenix Suns'),
 'POR': ('#E03A3E', '#000000', 'POR', 'Portland Trail Blazers'),
 'SAC': ('#5A2D81', '#63727A', 'SAC', 'Sacramento Kings'),
 'SA':  ('#000000', '#C4CED4', 'SAS', 'San Antonio Spurs'),
 'TOR': ('#CE1141', '#000000', 'TOR', 'Toronto Raptors'),
 'UTAH':('#4E008E', '#79A3DC', 'UTA', 'Utah Jazz'),
 'WSH': ('#002B5C', '#E31837', 'WAS', 'Washington Wizards'),
}

def lum(hexc):
    h = hexc.lstrip('#'); r, g, b = (int(h[i:i+2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b

def fetch(eid):
    out = subprocess.run(['curl', '-s', f'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={eid}'],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)

def ma(s): return tuple(int(x) for x in s.split('-'))

def build(d):
    comp = d['header']['competitions'][0]
    side = {c['homeAway']: c for c in comp['competitors']}
    order = [side['away']['team']['abbreviation'], side['home']['team']['abbreviation']]
    final = {c['team']['abbreviation']: int(c['score']) for c in comp['competitors']}
    players, oreb = {}, {}
    for t in d['boxscore']['players']:
        ab = t['team']['abbreviation']; s = t['statistics'][0]; L = s['labels']; rows = []
        for a in s['athletes']:
            if a.get('didNotPlay') or not a['stats']: continue
            st = dict(zip(L, a['stats']))
            rows.append(dict(name=a['athlete']['displayName'], pts=int(st['PTS']), reb=int(st['REB']), ast=int(st['AST']),
                             fg=ma(st['FG']), tp=ma(st['3PT']), ft=ma(st['FT']), to=int(st['TO'])))
        players[ab] = rows
    for t in d['boxscore']['teams']:
        oreb[t['team']['abbreviation']] = int({s['name']: s['displayValue'] for s in t['statistics']}['offensiveRebounds'])
    when = datetime.datetime.fromisoformat(comp['date'].replace('Z', '+00:00')).astimezone(ZoneInfo('America/New_York'))
    venue = d.get('gameInfo', {}).get('venue', {})
    ctx = f"{when.strftime('%b')} {when.day}, {when.year}"
    if venue.get('fullName'): ctx += f"<br>{html.escape(venue['fullName'])}"
    return order, final, players, oreb, ctx

JERSEY = "M60 0 C70 38 130 38 140 0 L172 0 C176 40 190 62 200 70 L200 260 L0 260 L0 70 C10 62 24 40 28 0 Z"

def rgb(hexc):
    h = hexc.lstrip('#'); return [int(h[i:i+2], 16) for i in (0, 2, 4)]

def cdist(x, y):
    return sum((p - q) ** 2 for p, q in zip(rgb(x), rgb(y))) ** 0.5

def resolve_clash(A, H):
    """If both primaries are too similar, switch the team whose secondary stands out more against the other's primary."""
    if cdist(A[0], H[0]) > 120:
        return A, H
    sw = lambda t: (t[1], t[0], t[2], t[3])
    if cdist(A[1], H[0]) >= cdist(H[1], A[0]):
        return sw(A), H
    return A, sw(H)

def hero(order, final):
    a, h = order  # away left, home right
    A, H = resolve_clash(TEAMS[a], TEAMS[h])
    def mark(t, cx):
        prim, sec, abbr, name = t
        fg = '#fff' if lum(prim) < 0.5 else '#111'
        bar = sec if abs(lum(sec) - lum(prim)) > 0.12 else fg
        return f"""<text x="{cx}" y="300" text-anchor="middle" font-family="Inter" font-weight="900" font-size="168" fill="{fg}" letter-spacing="-6">{abbr}</text>
<rect x="{cx-60}" y="334" width="120" height="8" fill="{bar}"/>
<text x="{cx}" y="392" text-anchor="middle" font-family="Inter" font-weight="700" font-size="22" fill="{fg}" fill-opacity="0.75" letter-spacing="4">{html.escape(name.upper())}</text>"""
    def wm(t, x):
        prim = t[0]; c = '#fff' if lum(prim) < 0.5 else '#000'
        return f'<text x="{x}" y="470" text-anchor="middle" font-family="Inter" font-weight="900" font-size="300" fill="{c}" fill-opacity="0.07" letter-spacing="-12">{t[2]}</text>'
    return f"""<svg width="1080" height="520" viewBox="0 0 1080 520" xmlns="http://www.w3.org/2000/svg">
<rect width="1080" height="520" fill="{H[0]}"/>
<defs><clipPath id="ca"><polygon points="0,0 620,0 460,520 0,520"/></clipPath><clipPath id="ch"><polygon points="620,0 1080,0 1080,520 460,520"/></clipPath></defs>
<polygon points="0,0 620,0 460,520 0,520" fill="{A[0]}"/>
<line x1="620" y1="0" x2="460" y2="520" stroke="{A[1]}" stroke-width="8"/>
<line x1="634" y1="0" x2="474" y2="520" stroke="{H[1]}" stroke-width="8"/>
{mark(A, 255)}{mark(H, 825)}

</svg>"""

def page(order, final, players, oreb, ctx, account=None, handle=None):
    if account and account in order and order[0] != account:
        order = [account, order[0]]
    a, h = order
    def tot(ab):
        r = players[ab]; S = lambda k: sum(x[k] for x in r); S2 = lambda k: (sum(x[k][0] for x in r), sum(x[k][1] for x in r))
        return dict(fg=S2('fg'), tp=S2('tp'), ft=S2('ft'), reb=S('reb'), oreb=oreb[ab], ast=S('ast'), to=S('to'))
    TA, TH = tot(a), tot(h)
    pct = lambda m: 100 * m[0] / m[1] if m[1] else 0
    spec = [('Field goals', 'fg', True), ('3-pointers', 'tp', True), ('Free throws', 'ft', True),
            ('Rebounds', 'reb', True), ('Off. rebounds', 'oreb', True), ('Assists', 'ast', True), ('Turnovers', 'to', False)]
    srows = ''
    for lab, k, hib in spec:
        va, vh = TA[k], TH[k]
        na, nh = (pct(va), pct(vh)) if isinstance(va, tuple) else (va, vh)
        ba = na > nh if hib else na < nh; bh = nh > na if hib else nh < na
        def cell(v, n, best, sd):
            if isinstance(v, tuple):
                m, s = f'{n:.1f}%', f'<span class="ma">{v[0]}-{v[1]}</span>'
                inner = f'{m}{s}' if sd == 'L' else f'{s}{m}'
            else: inner = str(v)
            return f'<div class="v {sd}{" best" if best else ""}">{inner}</div>'
        srows += f'<div class="sr">{cell(va, na, ba, "L")}<div class="lab">{lab}</div>{cell(vh, nh, bh, "R")}</div>'
    RA, RH = resolve_clash(TEAMS[a], TEAMS[h]); RES = {a: RA, h: RH}
    def dot(ab):
        p, s = RES[ab][0], RES[ab][1]
        return f'<span class="dot" style="background:{p};box-shadow:inset 0 0 0 2px {s}"></span>'
    win = a if final[a] > final[h] else h
    def sc(ab, sd):
        st = 'color:#fff;font-weight:800' if ab == win else 'color:#4a4f55;font-weight:500'
        return f'<div class="sc {sd}"><div class="big" style="{st}">{final[ab]}</div></div>'
    tops = ''
    for ab in (a, h):
        r = max(players[ab], key=lambda r: (r['pts'], r['reb'] + r['ast']))
        tops += f'<div class="tp"><div class="tl">{dot(ab)}{TEAMS[ab][2]} top performer</div><div class="pn">{html.escape(r["name"])}</div><div class="ps">{r["pts"]} PTS &nbsp;&middot;&nbsp; {r["reb"]} REB &nbsp;&middot;&nbsp; {r["ast"]} AST</div></div>'
    hd = ''
    if handle:
        hp, hs = RES[account][0], RES[account][1]
        hd = f'<div class="hd"><i style="background:{hp};box-shadow:inset 0 0 0 2px {hs}"></i>{html.escape(handle)}</div>'
    css = """*{margin:0;padding:0;box-sizing:border-box}
.hd{display:flex;justify-content:flex-end;align-items:center;gap:10px;font-size:15px;color:#8b9198;font-weight:600;margin-top:22px}
.hd i{display:inline-block;width:14px;height:14px;border-radius:3px}
body{background:#111315;color:#f2f3f4;font-family:Inter,sans-serif;font-feature-settings:'tnum' 1;-webkit-font-smoothing:antialiased}
.wrap{width:1080px;height:1350px;display:flex;flex-direction:column}
.hero{position:relative;height:520px}
.pill{position:absolute;top:34px;left:50%;transform:translateX(-50%);background:#111315;color:#fff;font-weight:800;font-size:20px;letter-spacing:5px;padding:10px 22px 10px 27px;border-radius:4px}
.body{padding:0 84px 44px;flex:1;display:flex;flex-direction:column}
.scores{display:flex;align-items:center;padding:24px 0 20px;border-bottom:1.5px solid #2a2e33}
.sc{flex:1;display:flex;flex-direction:column}.sc.R{align-items:flex-end}
.big{font-size:104px;letter-spacing:-4px;line-height:1}
.tn{font-size:20px;color:#8b9198;font-weight:600;margin-top:8px;white-space:nowrap}
.ctx{font-size:16px;color:#6b7178;font-weight:500;text-align:center;line-height:1.5;align-self:flex-end;padding-bottom:4px}
.sh{display:flex;justify-content:space-between;font-size:15px;font-weight:700;color:#8b9198;letter-spacing:2px;text-transform:uppercase;padding:22px 0 10px;border-bottom:1.5px solid #2a2e33}
.sh span{display:flex;align-items:center;gap:10px}
.sr{display:grid;grid-template-columns:1fr 220px 1fr;align-items:center;padding:10px 0;border-bottom:1.5px solid #1f2226}
.lab{text-align:center;font-size:18px;color:#8b9198;font-weight:600}
.v{font-size:26px;font-weight:500;color:#7d838a}.v.best{color:#fff;font-weight:700}.v.L{text-align:left}.v.R{text-align:right}
.ma{font-size:16px;color:#6b7178;font-weight:500;margin:0 12px}
.tops{margin-top:auto;display:flex;border-top:1.5px solid #2a2e33}
.tp{flex:1;padding:26px 0 0}.tp+.tp{border-left:1.5px solid #2a2e33;padding-left:40px}
.tl{font-size:15px;font-weight:700;color:#8b9198;letter-spacing:2px;text-transform:uppercase;display:flex;align-items:center;gap:12px}
.dot{width:14px;height:14px;border-radius:3px;display:inline-block}
.pn{font-size:30px;font-weight:700;margin-top:12px}.ps{font-size:21px;color:#b9bec4;font-weight:500;margin-top:6px}"""
    return f"""<html><head><style>{css}</style></head><body><div class="wrap">
<div class="hero">{hero(order, final)}<div class="pill">FINAL</div></div>
<div class="body"><div class="scores">{sc(a,'L')}<div class="ctx">{ctx}</div>{sc(h,'R')}</div>
<div class="sh"><span>{dot(a)}{TEAMS[a][2]}</span><span>Team stats</span><span>{TEAMS[h][2]}{dot(h)}</span></div>{srows}
<div class="tops">{tops}</div>{hd}</div></div></body></html>"""

if __name__ == '__main__':
    import argparse
    ap_ = argparse.ArgumentParser(); ap_.add_argument('event'); ap_.add_argument('out', nargs='?')
    ap_.add_argument('--account', help='team whose X account is posting; shown first')
    ap_.add_argument('--handle', help='X handle shown in the footer')
    o = ap_.parse_args(); eid = o.event; out = o.out or f'matchup_{eid}.png'
    args = build(fetch(eid))
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path='/usr/bin/google-chrome')
        pg = b.new_page(viewport={'width': 1080, 'height': 1350}, device_scale_factor=2)
        pg.set_content(page(*args, account=o.account, handle=o.handle)); pg.wait_for_timeout(300)
        pg.screenshot(path=out); b.close()
    print(out)
