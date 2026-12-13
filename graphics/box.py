"""Box score template. Usage: python3 box_template.py <ESPN_EVENT_ID> <TEAM_ABBR as ESPN uses it, e.g. BOS or SA> [out.png]"""
import sys, html
from playwright.sync_api import sync_playwright
from .matchup import TEAMS, JERSEY, lum, fetch, ma, resolve_clash

def rgba(hexc, a):
    h = hexc.lstrip('#'); return f'rgba({int(h[0:2],16)},{int(h[2:4],16)},{int(h[4:6],16)},{a})'

# A stat is highlighted only when it stands out: the team's leader in that stat clearing a
# floor, or anyone reaching a big number (two players with 32 and 30 both light up).
# A team-leading 1 steal or 2 blocks is not highlighted.
LEADER_FLOOR = {'pts': 15, 'reb': 8, 'ast': 6, 'stl': 3, 'blk': 3}
STANDOUT = {'pts': 30, 'reb': 15, 'ast': 12, 'stl': 5, 'blk': 5}


def notable(k, v, team_best):
    return v >= STANDOUT[k] or (v == team_best and v >= LEADER_FLOOR[k])


def build(d, ab):
    comp = d['header']['competitions'][0]
    final = {c['team']['abbreviation']: int(c['score']) for c in comp['competitors']}
    opp = [k for k in final if k != ab][0]
    home = {c['team']['abbreviation']: c['homeAway'] for c in comp['competitors']}[ab] == 'home'
    t = [x for x in d['boxscore']['players'] if x['team']['abbreviation'] == ab][0]
    s = t['statistics'][0]; L = s['labels']; rows = []
    for a in s['athletes']:
        if a.get('didNotPlay') or not a['stats']: continue
        st = dict(zip(L, a['stats']))
        rows.append(dict(name=a['athlete']['displayName'], short=a['athlete'].get('shortName', a['athlete']['displayName']),
                         pos=a['athlete'].get('position', {}).get('abbreviation', ''), starter=a['starter'],
                         min=int(st['MIN'] or 0), pts=int(st['PTS']), reb=int(st['REB']), ast=int(st['AST']),
                         fg=ma(st['FG']), tp=ma(st['3PT']), ft=ma(st['FT']), stl=int(st['STL']), blk=int(st['BLK']),
                         to=int(st['TO']), pm=int(st['+/-'].replace('+', '') or 0)))
    return rows, final, opp, home

def page(ab, rows, final, opp, home, account=None, handle=None):
    away, hm = (opp, ab) if home else (ab, opp)
    A, H = resolve_clash(TEAMS[away], TEAMS[hm])
    prim, sec, abbr, name = H if home else A
    dark_prim = lum(prim) < 0.08
    tint = rgba(sec, 0.34) if dark_prim else rgba(prim, 0.55)
    band_txt = '#fff' if lum(prim) < 0.5 else '#111'
    jtxt = prim if lum(prim) < 0.5 else '#111'
    trim = sec if abs(lum(sec) - 1.0) > 0.08 else prim
    opp_mode = account is not None and account != ab
    tick_bg, tick_sh = prim, sec
    if opp_mode:
        tint = 'rgba(255,255,255,0.13)'; tick_bg, tick_sh = '#4a4f55', '#4a4f55'
    starters = [r for r in rows if r['starter']]
    bench = sorted([r for r in rows if not r['starter'] and r['min'] >= 1], key=lambda r: -r['min'])
    tiny = [r for r in rows if not r['starter'] and r['min'] < 1]
    lead = {k: max(r[k] for r in rows) for k in ['pts', 'reb', 'ast', 'stl', 'blk']}
    def c(r, k):
        v = r[k]
        if notable(k, v, lead[k]):
            return f'<td class="lead" style="background:{tint}">{v}</td>'
        return f'<td>{v}</td>'
    def pm(v):
        if v > 0: return f'<span style="color:#4ad27a">+{v}</span>'
        if v < 0: return f'<span style="color:#ff6159">&minus;{abs(v)}</span>'
        return '<span style="color:#8b9198">0</span>'
    def row(r, st):
        pos = f'<span class="pos">{r["pos"]}</span>' if st else ''
        return (f'<tr><td class="pl">{html.escape(r["name"])}{pos}</td><td>{r["min"]}</td>{c(r,"pts")}{c(r,"reb")}{c(r,"ast")}'
                f'<td>{r["fg"][0]}-{r["fg"][1]}</td><td>{r["tp"][0]}-{r["tp"][1]}</td><td>{r["ft"][0]}-{r["ft"][1]}</td>'
                f'{c(r,"stl")}{c(r,"blk")}<td>{r["to"]}</td><td>{pm(r["pm"])}</td></tr>')
    sec_row = lambda t: f'<tr class="sec"><td colspan="12"><span class="tick" style="background:{tick_bg};box-shadow:inset 0 0 0 2px {tick_sh}"></span>{t}</td></tr>'
    body = sec_row('Starters') + ''.join(row(r, True) for r in starters)
    body += sec_row('Bench') + ''.join(row(r, False) for r in bench)
    note = ''
    if tiny:
        S = lambda k: sum(r[k] for r in tiny); S2 = lambda k, i: sum(r[k][i] for r in tiny)
        body += (f'<tr class="tiny"><td class="pl">{len(tiny)} player{"s" if len(tiny) > 1 else ""} under 1 min</td><td>&lt;1</td><td>{S("pts")}</td><td>{S("reb")}</td><td>{S("ast")}</td>'
                 f'<td>{S2("fg",0)}-{S2("fg",1)}</td><td>{S2("tp",0)}-{S2("tp",1)}</td><td>{S2("ft",0)}-{S2("ft",1)}</td>'
                 f'<td>{S("stl")}</td><td>{S("blk")}</td><td>{S("to")}</td><td>&mdash;</td></tr>')
        note = 'Under 1 min: ' + ', '.join(html.escape(r['short']) for r in tiny)
    T = lambda k: sum(r[k] for r in rows); T2 = lambda k: (sum(r[k][0] for r in rows), sum(r[k][1] for r in rows))
    fg, tp, ft = T2('fg'), T2('tp'), T2('ft')
    pct = lambda m: f'{100*m[0]/m[1]:.1f}%' if m[1] else '&mdash;'
    body += (f'<tr class="tot"><td class="pl">Totals</td><td>240</td><td>{T("pts")}</td><td>{T("reb")}</td><td>{T("ast")}</td>'
             f'<td>{fg[0]}-{fg[1]}</td><td>{tp[0]}-{tp[1]}</td><td>{ft[0]}-{ft[1]}</td><td>{T("stl")}</td><td>{T("blk")}</td><td>{T("to")}</td><td></td></tr>')
    body += f'<tr class="pct"><td class="pl">Percentages</td><td></td><td></td><td></td><td></td><td>{pct(fg)}</td><td>{pct(tp)}</td><td>{pct(ft)}</td><td colspan="4"></td></tr>'
    hd = ''
    if handle:
        ap, asec = TEAMS[account][0], TEAMS[account][1]
        hd = f'<span class="hd"><i style="background:{ap};box-shadow:inset 0 0 0 2px {asec}"></i>{html.escape(handle)}</span>'
    won = final[ab] > final[opp]
    oabbr = TEAMS[opp][2]
    vs = f'{"vs" if home else "at"} {oabbr}'
    wm_c = '#fff' if lum(prim) < 0.5 else '#000'
    jersey = f'''<svg width="96" height="125" viewBox="-6 -6 212 272"><path d="{JERSEY}" fill="#fff" stroke="{trim}" stroke-width="12" stroke-linejoin="round"/>
<text x="100" y="150" text-anchor="middle" font-family="Inter" font-weight="900" font-size="58" fill="{jtxt}">{abbr}</text><rect x="0" y="236" width="200" height="12" fill="{trim}"/></svg>'''
    css = f"""*{{margin:0;padding:0;box-sizing:border-box}}
body{{background:#111315;color:#f2f3f4;font-family:Inter,sans-serif;font-feature-settings:'tnum' 1;-webkit-font-smoothing:antialiased}}
.wrap{{width:1080px;height:1350px;display:flex;flex-direction:column}}
.band{{position:relative;height:210px;background:{'#1c1f23' if opp_mode else prim};overflow:hidden;display:flex;align-items:center;padding:0 56px;gap:30px;color:{'#f2f3f4' if opp_mode else band_txt}}}
.band::after{{content:'';position:absolute;left:0;right:0;bottom:0;height:{'2px' if opp_mode else '10px'};background:{'#2a2e33' if opp_mode else sec}}}
.edge{{position:absolute;left:0;top:0;bottom:0;width:16px;background:linear-gradient({prim} 0 0) top/100% 70% no-repeat,{sec}}}
.olab{{font-size:15px;font-weight:800;letter-spacing:3px;color:#8b9198;margin-bottom:8px}}
.hd{{display:flex;align-items:center;gap:10px;color:#8b9198;font-weight:600}}
.hd i{{display:inline-block;width:14px;height:14px;border-radius:3px}}
.wm{{position:absolute;right:-20px;top:-40px;font-size:260px;font-weight:900;letter-spacing:-10px;color:{wm_c};opacity:0.07;line-height:1}}
.tn{{font-size:{'42px' if opp_mode else '50px'};font-weight:800;letter-spacing:-0.5px;position:relative}}
.sub{{font-size:20px;font-weight:600;opacity:0.75;margin-top:8px;letter-spacing:0.5px}}
.score{{margin-left:auto;text-align:right;position:relative}}
.score .n{{font-size:{'80px' if opp_mode else '96px'};color:{'#b9bec4' if opp_mode else 'inherit'};font-weight:800;letter-spacing:-3px;line-height:1}}
.score .l{{font-size:15px;font-weight:700;letter-spacing:3px;opacity:0.75;margin-top:4px}}
.body{{padding:12px 56px 40px;flex:1;display:flex;flex-direction:column}}
table{{width:100%;table-layout:fixed;border-collapse:collapse;font-size:23px}}
col.p{{width:268px}} col.s{{width:51px}} col.m{{width:90px}} col.pm{{width:66px}}
th{{font-size:14px;font-weight:700;color:#8b9198;letter-spacing:1px;text-align:right;padding:18px 6px 10px;border-bottom:1.5px solid #2a2e33}}
th:first-child{{text-align:left;padding-left:0}}
td{{padding:16px 6px;border-bottom:1.5px solid #1f2226;text-align:right;font-weight:500}}
td.pl{{text-align:left;padding-left:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.pos{{color:#6b7178;font-size:15px;font-weight:700;margin-left:10px}}
td.lead{{font-weight:800;color:#fff;border-radius:4px}}
tr.sec td{{font-size:14px;font-weight:700;color:#8b9198;letter-spacing:2px;text-transform:uppercase;text-align:left;padding:18px 0 8px;border-bottom:1.5px solid #2a2e33}}
.tick{{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:10px;vertical-align:-1px}}
tr.tiny td{{color:#5d636a;font-size:19px}}
tr.tot td{{font-weight:800;border-top:2px solid #4a4f55}}
tr.pct td{{color:#b9bec4;font-size:19px;border-bottom:none}}
.ft{{margin-top:auto;display:flex;justify-content:space-between;align-items:center;font-size:15px;color:#6b7178}}
.key{{display:inline-block;width:14px;height:14px;border-radius:3px;margin-right:8px;vertical-align:-2px;background:{tint}}}"""
    return f"""<html><head><style>{css}</style></head><body><div class="wrap">
<div class="band">{'<div class="edge"></div>' if opp_mode else f'<div class="wm">{abbr}</div>'}<div>{'<div class="olab">OPPONENT</div>' if opp_mode else ''}<div class="tn">{name}</div><div class="sub">{"W" if won else "L"} {final[ab]}&ndash;{final[opp]} {vs}</div></div>
<div class="score"><div class="n">{final[ab]}</div><div class="l">FINAL</div></div></div>
<div class="body"><table><colgroup><col class="p"><col class="s"><col class="s"><col class="s"><col class="s"><col class="m"><col class="m"><col class="m"><col class="s"><col class="s"><col class="s"><col class="pm"></colgroup>
<thead><tr><th>PLAYER</th><th>MIN</th><th>PTS</th><th>REB</th><th>AST</th><th>FG</th><th>3PT</th><th>FT</th><th>STL</th><th>BLK</th><th>TO</th><th>+/&minus;</th></tr></thead>
<tbody>{body}</tbody></table>
<div class="ft"><span><span class="key"></span>Standout stat</span><span>{note}</span>{hd}</div></div></div></body></html>"""

if __name__ == '__main__':
    import argparse
    ap_ = argparse.ArgumentParser(); ap_.add_argument('event'); ap_.add_argument('team'); ap_.add_argument('out', nargs='?')
    ap_.add_argument('--account', help='team whose X account is posting (renders opponent style if different from team)')
    ap_.add_argument('--handle', help='X handle shown in the footer')
    o = ap_.parse_args(); eid, ab = o.event, o.team
    out = o.out or f'box_{eid}_{ab}.png'
    args = build(fetch(eid), ab)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path='/usr/bin/google-chrome')
        pg = b.new_page(viewport={'width': 1080, 'height': 1350}, device_scale_factor=2)
        pg.set_content(page(ab, *args, account=o.account, handle=o.handle)); pg.wait_for_timeout(300)
        pg.screenshot(path=out); b.close()
    print(out)
