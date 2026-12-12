"""ESPN data access (unofficial public endpoints)."""
import hashlib
import json
import datetime as dt
import requests

BASE = 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba'
_session = requests.Session()
_session.headers['User-Agent'] = 'nba-final-graphics/1.0'


def scoreboard(date: dt.date) -> list:
    """Games on a date (US calendar date as ESPN uses it)."""
    r = _session.get(f'{BASE}/scoreboard', params={'dates': date.strftime('%Y%m%d')}, timeout=20)
    r.raise_for_status()
    games = []
    for e in r.json().get('events', []):
        comp = e['competitions'][0]
        st = comp['status']['type']
        games.append({
            'id': e['id'],
            'start': e['date'],
            'completed': bool(st.get('completed')) and st.get('name') == 'STATUS_FINAL',
            'status': st.get('name'),
            'teams': [c['team']['abbreviation'] for c in comp['competitors']],
            'short': e.get('shortName', ''),
        })
    return games


def summary(event_id: str) -> dict:
    r = _session.get(f'{BASE}/summary', params={'event': event_id}, timeout=20)
    r.raise_for_status()
    return r.json()


def box_fingerprint(d: dict) -> str:
    """Hash of the player box score, used to wait until stat corrections settle."""
    parts = []
    for t in d.get('boxscore', {}).get('players', []):
        for a in t['statistics'][0]['athletes']:
            parts.append((t['team']['abbreviation'], a['athlete']['id'], tuple(a.get('stats') or [])))
    parts.sort()
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def is_final(d: dict) -> bool:
    st = d['header']['competitions'][0]['status']['type']
    return bool(st.get('completed')) and st.get('name') == 'STATUS_FINAL'
