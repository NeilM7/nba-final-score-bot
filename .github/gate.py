"""Quick, cheap check for the GitHub Actions workflow: is any tracked game final and not yet posted?

Writes due=true/false to $GITHUB_OUTPUT. Needs only `requests`; never touches secrets or git.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import cloud_run  # noqa: E402

cfg, state = cloud_run.config(), cloud_run.load_state()
try:
    games = [g for g in cloud_run.pending_games(cfg, state, horizon_min=0) if g['status'] == 'final']
except Exception as e:  # ESPN hiccup: try the full check anyway, it retries on its own
    print('scoreboard error:', e)
    games = [{'matchup': '?'}]
print('finished and unposted:', ', '.join(g['matchup'] for g in games) or 'none')
out = os.environ.get('GITHUB_OUTPUT')
if out:
    with open(out, 'a') as f:
        f.write(f"due={'true' if games else 'false'}\n")
