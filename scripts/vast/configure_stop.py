"""Interactively save the rental's stop credentials outside the upload directory."""
import getpass
import json
import os
from pathlib import Path

instance_id = int(input('Vast INSTANCE ID (not machine/host ID): '))
key = getpass.getpass('Vast API key (hidden): ').strip()
if not key:
    raise SystemExit('Empty key; nothing saved')
folder = Path('/root/.config/job-extraction')
folder.mkdir(parents=True, exist_ok=True)
folder.chmod(0o700)
path = folder / 'vast.json'
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as stream:
    json.dump({'instance_id': instance_id, 'api_key': key}, stream)
path.chmod(0o600)
print(f'Saved stop configuration for instance {instance_id}; compare with the Vast console.')
