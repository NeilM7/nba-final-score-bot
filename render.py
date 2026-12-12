"""Renders the three graphics for one posting account."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

from graphics import matchup, box


class Renderer:
    def __init__(self):
        self._pw = sync_playwright().start()
        kw = {}
        if os.environ.get('CHROME_PATH'):
            kw['executable_path'] = os.environ['CHROME_PATH']
        self._browser = self._pw.chromium.launch(**kw)

    def close(self):
        self._browser.close()
        self._pw.stop()

    def _shot(self, html: str, out: Path):
        page = self._browser.new_page(viewport={'width': 1080, 'height': 1350}, device_scale_factor=2)
        try:
            page.set_content(html, wait_until='load')
            page.wait_for_timeout(250)
            page.screenshot(path=str(out))
        finally:
            page.close()

    def render_account_set(self, d: dict, account: str, handle: str, outdir: Path) -> dict:
        """account: ESPN team abbreviation of the posting account (e.g. 'LAL', 'UTAH')."""
        outdir.mkdir(parents=True, exist_ok=True)
        comp = d['header']['competitions'][0]
        teams = [c['team']['abbreviation'] for c in comp['competitors']]
        opp = [t for t in teams if t != account][0]
        files = {
            'matchup': outdir / '1_matchup.png',
            'own_box': outdir / '2_own_box.png',
            'opp_box': outdir / '3_opponent_box.png',
        }
        self._shot(matchup.page(*matchup.build(d), account=account, handle=handle), files['matchup'])
        self._shot(box.page(account, *box.build(d, account), account=account, handle=handle), files['own_box'])
        self._shot(box.page(opp, *box.build(d, opp), account=account, handle=handle), files['opp_box'])
        return files
