"""Minimal X API v2 client using OAuth 2.0 user tokens (one token file per team account)."""
import base64
import json
import os
import time
from pathlib import Path
import requests

API = 'https://api.x.com/2'
TOKEN_URL = 'https://api.x.com/2/oauth2/token'
AUTHORIZE_URL = 'https://x.com/i/oauth2/authorize'
SCOPES = 'tweet.read tweet.write users.read media.write offline.access'
TOKEN_DIR = Path(__file__).parent / 'tokens'


class AccountMismatch(Exception):
    pass


def _load_env_file():
    p = Path(__file__).parent / '.env'
    if p.exists():
        for line in p.read_text().splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())


def client_credentials():
    _load_env_file()
    cid = os.environ.get('X_CLIENT_ID')
    secret = os.environ.get('X_CLIENT_SECRET')
    if not cid or not secret:
        raise SystemExit('Set X_CLIENT_ID and X_CLIENT_SECRET (see README).')
    return cid, secret


def _basic_auth():
    cid, secret = client_credentials()
    return 'Basic ' + base64.b64encode(f'{cid}:{secret}'.encode()).decode()


def token_request(data: dict) -> dict:
    r = requests.post(TOKEN_URL, data=data, timeout=30,
                      headers={'Authorization': _basic_auth(),
                               'Content-Type': 'application/x-www-form-urlencoded'})
    if r.status_code != 200:
        raise RuntimeError(f'Token request failed ({r.status_code}): {r.text[:300]}')
    tok = r.json()
    tok['obtained_at'] = int(time.time())
    return tok


def save_tokens(team: str, tok: dict):
    TOKEN_DIR.mkdir(exist_ok=True)
    p = TOKEN_DIR / f'{team}.json'
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(tok, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(p)


class XAccount:
    """One connected team account."""

    def __init__(self, team: str, expected_handle: str):
        self.team = team
        self.expected = expected_handle.lstrip('@').lower()
        p = TOKEN_DIR / f'{team}.json'
        if not p.exists():
            raise FileNotFoundError(f'No tokens for {team}. Run: python connect_account.py {team}')
        self.tok = json.loads(p.read_text())
        self._verified = False

    # --- tokens -------------------------------------------------------------
    def _access_token(self):
        age = time.time() - self.tok.get('obtained_at', 0)
        if age > self.tok.get('expires_in', 7200) - 300:
            self.refresh()
        return self.tok['access_token']

    def refresh(self):
        cid, _ = client_credentials()
        new = token_request({'grant_type': 'refresh_token',
                             'refresh_token': self.tok['refresh_token'], 'client_id': cid})
        if 'refresh_token' not in new:  # keep the old one if X didn't rotate it
            new['refresh_token'] = self.tok['refresh_token']
        new['username'] = self.tok.get('username')
        self.tok = new
        save_tokens(self.team, new)

    def _req(self, method, url, **kw):
        for attempt in range(2):
            h = kw.pop('headers', {})
            h['Authorization'] = f'Bearer {self._access_token()}'
            r = requests.request(method, url, headers=h, timeout=60, **kw)
            if r.status_code == 401 and attempt == 0:
                self.refresh()
                continue
            return r
        return r

    # --- safety check -------------------------------------------------------
    def verify(self):
        """Confirms these tokens belong to the expected handle. Never post without this."""
        if self._verified:
            return
        r = self._req('GET', f'{API}/users/me')
        if r.status_code != 200:
            raise RuntimeError(f'{self.team}: could not read account ({r.status_code}): {r.text[:200]}')
        username = r.json()['data']['username'].lower()
        if username != self.expected:
            raise AccountMismatch(f'{self.team} tokens belong to @{username}, expected @{self.expected}. Not posting.')
        self._verified = True

    # --- posting ------------------------------------------------------------
    def upload_image(self, path: Path) -> str:
        with open(path, 'rb') as fh:
            r = self._req('POST', f'{API}/media/upload',
                          files={'media': (path.name, fh, 'image/png')},
                          data={'media_category': 'tweet_image'})
        if r.status_code not in (200, 201):
            raise RuntimeError(f'Upload failed ({r.status_code}): {r.text[:300]}')
        return r.json()['data']['id']

    def post(self, text: str, media_id: str = None, reply_to: str = None) -> str:
        self.verify()
        body = {'text': text}
        if media_id:
            body['media'] = {'media_ids': [media_id]}
        if reply_to:
            body['reply'] = {'in_reply_to_tweet_id': reply_to}
        r = self._req('POST', f'{API}/tweets', json=body)
        if r.status_code not in (200, 201):
            raise RuntimeError(f'Post failed ({r.status_code}): {r.text[:300]}')
        return r.json()['data']['id']
