"""Connect one X account to the app (run once per team account).

Usage:  python connect_account.py LAL

1. Log in to that team's X account in your browser first.
2. Open the link this prints, approve the app.
3. If this runs on your own computer, it captures the reply automatically.
   If it runs on a server, your browser will land on a page that won't load:
   copy that page's full address from the address bar and paste it here.
"""
import base64
import hashlib
import http.server
import json
import secrets
import sys
import threading
import urllib.parse
from pathlib import Path

import requests
import xclient

CONFIG = json.loads((Path(__file__).parent / 'config.json').read_text())
REDIRECT_URI = CONFIG.get('redirect_uri', 'http://127.0.0.1:8765/callback')


PENDING = Path(__file__).parent / 'tokens' / '.pending.json'


def _finish(team, handle, cid, verifier, redirected_url, state):
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(redirected_url).query).items()}
    if q.get('state') != state:
        sys.exit('State mismatch - start again.')
    if 'error' in q:
        sys.exit('Authorization was not granted: ' + q['error'])
    tok = xclient.token_request({'grant_type': 'authorization_code', 'code': q['code'],
                                 'redirect_uri': REDIRECT_URI, 'code_verifier': verifier, 'client_id': cid})
    me = requests.get(xclient.API + '/users/me', headers={'Authorization': 'Bearer ' + tok['access_token']}, timeout=30)
    me.raise_for_status()
    username = me.json()['data']['username']
    if username.lower() != handle.lower():
        sys.exit(f'You approved as @{username}, but {team} is configured for @{handle}. Nothing was saved.')
    tok['username'] = username
    xclient.save_tokens(team, tok)
    print(f'Done. {team} is connected as @{username}.')


def two_step():
    """python connect_account.py TEAM --url        -> prints link, remembers the secret parts
       python connect_account.py TEAM --finish URL -> completes with the address the browser landed on"""
    team = sys.argv[1]
    handle = CONFIG['accounts'][team]['handle'].lstrip('@')
    cid, _ = xclient.client_credentials()
    if sys.argv[2] == '--url':
        verifier = secrets.token_urlsafe(64)[:96]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        state = secrets.token_urlsafe(24)
        xclient.TOKEN_DIR.mkdir(exist_ok=True)
        PENDING.write_text(json.dumps({'team': team, 'verifier': verifier, 'state': state}))
        print(xclient.AUTHORIZE_URL + '?' + urllib.parse.urlencode({
            'response_type': 'code', 'client_id': cid, 'redirect_uri': REDIRECT_URI,
            'scope': xclient.SCOPES, 'state': state,
            'code_challenge': challenge, 'code_challenge_method': 'S256'}))
    else:
        p = json.loads(PENDING.read_text())
        if p['team'] != team:
            sys.exit('Pending connection is for ' + p['team'])
        _finish(team, handle, cid, p['verifier'], sys.argv[3], p['state'])
        PENDING.unlink()


def main():
    if len(sys.argv) >= 3 and sys.argv[2] in ('--url', '--finish'):
        return two_step()
    if len(sys.argv) != 2 or sys.argv[1] not in CONFIG['accounts']:
        print('Usage: python connect_account.py TEAM   (TEAM = one of: ' + ', '.join(CONFIG['accounts']) + ')')
        sys.exit(1)
    team = sys.argv[1]
    handle = CONFIG['accounts'][team]['handle'].lstrip('@')
    cid, _ = xclient.client_credentials()

    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    state = secrets.token_urlsafe(24)
    url = xclient.AUTHORIZE_URL + '?' + urllib.parse.urlencode({
        'response_type': 'code', 'client_id': cid, 'redirect_uri': REDIRECT_URI,
        'scope': xclient.SCOPES, 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256'})

    print(f'\nConnecting {team} -> @{handle}')
    print('Make sure you are logged in to @' + handle + ' in your browser, then open:\n')
    print(url + '\n')

    result = {}
    parsed = urllib.parse.urlparse(REDIRECT_URI)

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            result.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'Connected. You can close this tab and return to the terminal.')

        def log_message(self, *a):
            pass

    server = None
    try:
        server = http.server.HTTPServer((parsed.hostname, parsed.port), H)
        threading.Thread(target=server.handle_request, daemon=True).start()
        print('Waiting for approval... (or paste the address you were sent to, then press Enter)')
    except OSError:
        print('Paste the full address your browser was sent to after approving:')

    import select
    while not result:
        ready, _, _ = select.select([sys.stdin], [], [], 1.0)
        if ready:
            line = sys.stdin.readline().strip()
            if line:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(line).query)
                result.update({k: v[0] for k, v in q.items()})
    if server:
        server.server_close()

    if result.get('state') != state:
        sys.exit('State mismatch - start again.')
    if 'error' in result:
        sys.exit('Authorization was not granted: ' + result['error'])

    tok = xclient.token_request({'grant_type': 'authorization_code', 'code': result['code'],
                                 'redirect_uri': REDIRECT_URI, 'code_verifier': verifier, 'client_id': cid})
    me = requests.get(xclient.API + '/users/me', headers={'Authorization': 'Bearer ' + tok['access_token']}, timeout=30)
    me.raise_for_status()
    username = me.json()['data']['username']
    if username.lower() != handle.lower():
        sys.exit(f'You approved as @{username}, but {team} is configured for @{handle}. '
                 f'Log in to @{handle} in your browser and run this again. Nothing was saved.')
    tok['username'] = username
    xclient.save_tokens(team, tok)
    print(f'Done. {team} is connected as @{username}.')


if __name__ == '__main__':
    main()
