"""User-invoked launch helper. Requires --create to start billable compute."""
import argparse
import getpass
import json
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--create', action='store_true')
    mode.add_argument('--status', action='store_true', help='Read existing Pods; never creates one')
    parser.add_argument('--gpu', choices=['a4500', 'a5000', '4000ada', 'a40', 'a6000'], default='a4500')
    parser.add_argument('--high075-a40', action='store_true')
    args = parser.parse_args()
    if args.high075_a40 and args.gpu != 'a40':
        parser.error('--high075-a40 requires --gpu a40')
    suffix = f'{args.gpu}-high075' if args.high075_a40 else args.gpu
    config = json.loads((ROOT / f'data/processed/extraction_planning/runpod-{suffix}.json').read_text())
    if not args.create and not args.status:
        print(json.dumps({k: config[k] for k in ['name', 'image', 'cloud', 'gpu', 'disk', 'mounts', 'ports']}, indent=2))
        print('No Pod created. Create the job_stop_api_key Runpod secret first; use --create to rent.')
        return
    key = getpass.getpass('Runpod API key (hidden): ').strip()
    if not key:
        raise SystemExit('Empty key; no request sent')
    request = urllib.request.Request('https://api.runpod.io/v2/pods',
        data=json.dumps(config).encode() if args.create else None,
        method='POST' if args.create else 'GET',
        headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            pod = json.load(response)
    except urllib.error.HTTPError as exc:
        # HTTPError is also a URLError. Handle it first so rejected requests do
        # not lose their status and provider explanation in the timeout message.
        raw = exc.read(16384).decode(errors='replace')
        try:
            error = json.loads(raw)
            explanation = {field: error[field] for field in ('title', 'detail', 'message', 'error')
                           if field in error and isinstance(error[field], str)}
            detail = json.dumps(explanation) if explanation else 'No plain-text error detail supplied.'
        except (ValueError, TypeError):
            detail = 'Non-JSON error response; body omitted.'
        print(f'Runpod HTTP {exc.code}: ' + detail.replace(key, '[REDACTED]')[:2000])
        raise SystemExit('Check existing Pods before another launch. No automatic retry was made.') from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = str(getattr(exc, 'reason', exc)).replace(key, '[REDACTED]')
        print(f'Connection error: {reason[:500]}')
        raise SystemExit('Check Runpod console BEFORE retrying a launch; a Pod may exist.') from None
    if args.status:
        pods = pod.get('pods', []) if isinstance(pod, dict) else pod
        if not isinstance(pods, list):
            raise SystemExit('Unexpected listing format; check the Runpod console.')
        for item in pods:
            print(json.dumps({k: item.get(k) for k in ['id', 'name', 'status', 'cost', 'cudaVersion']}))
        if not pods:
            print('No Pods returned by the API. Also check the console before relaunching.')
        return
    # Never print/store a returned env object, which might contain resolved secrets.
    summary = {k: pod.get(k) for k in ['id', 'status', 'cost', 'cudaVersion']}
    (ROOT / 'data/processed/extraction_planning/runpod-created.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))
    print('Use Connect > SSH over exposed TCP in the Runpod console. Confirm startup logs show watchdog armed.')


if __name__ == '__main__':
    main()
