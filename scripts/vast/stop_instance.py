"""Stop only the explicitly configured instance; never destroy its files."""
import json
import time
import urllib.request
from pathlib import Path

config = json.loads(Path('/root/.config/job-extraction/vast.json').read_text())
instance = int(config['instance_id'])
request = urllib.request.Request(
    f'https://console.vast.ai/api/v0/instances/{instance}',
    data=b'{"state":"stopped"}', method='PUT',
    headers={'Authorization': 'Bearer ' + config['api_key'],
             'Content-Type': 'application/json'})
for attempt in range(5):
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if json.load(response).get('success') is not True:
                raise RuntimeError('Vast did not confirm the stop request')
        print(f'Stop requested for instance {instance}. Confirm Stopped in Vast console.')
        break
    except Exception as exc:
        print(f'Stop attempt {attempt+1} failed: {type(exc).__name__}', flush=True)
        if attempt == 4:
            raise SystemExit('STOP INSTANCE MANUALLY IN VAST CONSOLE NOW') from None
        time.sleep(5)
