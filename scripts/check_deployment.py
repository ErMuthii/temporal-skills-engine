"""Read-only HTTPS checks for a deployed market app; never prints the session token."""

import argparse
import concurrent.futures
import getpass
import gzip
import json
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request

ROLES = (
    'software_engineering', 'data_ai', 'infrastructure',
    'cybersecurity', 'quality_assurance', 'mobile_development',
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True, help='Public HTTPS origin, without /api/v1')
    parser.add_argument('--expected-postings', type=int, default=194004)
    parser.add_argument('--requests', type=int, default=10)
    parser.add_argument('--concurrency', type=int, default=5)
    args = parser.parse_args()
    base = args.url.rstrip('/')
    origin = urllib.parse.urlsplit(base)
    if origin.scheme != 'https' or not origin.netloc or origin.path:
        parser.error('Use an HTTPS origin such as https://skills.example.com')
    if not 1 <= args.concurrency <= 10 or not 1 <= args.requests <= 100:
        parser.error('Use concurrency 1–10 and requests 1–100')
    token = getpass.getpass('Short-lived Clerk session token (hidden; not the secret API key): ')
    if token.startswith('Bearer '):
        token = token[7:]
    if not token or token.startswith(('sk_', 'pk_')):
        parser.error('Use your signed-in browser session token, not a Clerk API key')

    def get(path):
        request = urllib.request.Request(base + path, headers={
            'Authorization': 'Bearer ' + token, 'Accept-Encoding': 'gzip',
        })
        started = time.perf_counter()
        with urllib.request.urlopen(request, timeout=90) as response:
            body = response.read()
            elapsed = time.perf_counter() - started
            encoding = response.headers.get('Content-Encoding')
            decoded = gzip.decompress(body) if encoding == 'gzip' else body
            return json.loads(decoded), {
                'seconds': round(elapsed, 3), 'transfer_bytes': len(body),
                'encoding': encoding, 'cache_control': response.headers.get('Cache-Control'),
            }

    listing, _ = get('/api/v1/market/batches')
    batch = next(item for item in listing['items'] if item['status'] == 'completed')
    path = f"/api/v1/market/batches/{batch['batch_id']}/trends?compact=true"
    for role in (None, *ROLES):
        report, timing = get(path + (f'&role={role}' if role else ''))
        if report.get('format') != 'trend-columns/v1':
            raise RuntimeError('Server did not return the compact report format')
        if report['processed_postings'] != report['total_postings']:
            raise RuntimeError('Published report contains incomplete processing')
        if role is None and report['total_postings'] != args.expected_postings:
            raise RuntimeError(f"Unexpected posting count: {report['total_postings']}")
        print(json.dumps({'view': role or 'all', 'postings': report['total_postings'], **timing}),
              flush=True)
        del report

    # A small concurrent workload over one prepared pathway; timed through body download.
    # JSON parsing occurs after the measured interval. This is not browser-render timing.
    def repeat(_):
        _, timing = get(path + '&role=software_engineering')
        return timing['seconds']

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        times = list(pool.map(repeat, range(args.requests)))
    print(json.dumps({'concurrent_requests': len(times), 'concurrency': args.concurrency,
                      'median_seconds': round(statistics.median(times), 3),
                      'maximum_seconds': max(times)}, indent=2))
    print('Also check browser rendering, CV upload and PDF download before sharing the URL.')


if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as error:
        raise SystemExit(f'HTTP {error.code}; check authentication and server logs. '
                         'A 401 may mean the short-lived session token expired.') from None
