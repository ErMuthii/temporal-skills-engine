"""Select the A40's high-score buckets from the retained archive already on Drive."""

import gzip
import hashlib
import json
import os
from pathlib import Path

ROOT = Path('/workspace/job-extraction')
SOURCE = ROOT / 'input/retained-original.jsonl.gz'
DEST = ROOT / 'input/retained.jsonl.gz'
PACKAGE = ROOT / 'package.json'


def sha256(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def bucket(key):
    return int.from_bytes(hashlib.blake2b(key.encode(), digest_size=8).digest(), 'big') % 64


def inspect_selected(path):
    lines = hashlib.sha256()
    count = 0
    with gzip.open(path, 'rb') as stream:
        for line in stream:
            lines.update(line)
            count += 1
    return count, lines.hexdigest()


def main():
    package = json.loads(PACKAGE.read_text())
    selection = package['selection']
    if not DEST.exists():
        if sha256(SOURCE) != package['source_retained_sha256']:
            raise ValueError('Downloaded retained archive checksum differs')
        temporary = DEST.with_suffix(DEST.suffix + '.tmp')
        count = 0
        lines = hashlib.sha256()
        try:
            with gzip.open(SOURCE, 'rb') as source, temporary.open('wb') as raw:
                with gzip.GzipFile(filename='', fileobj=raw, mode='wb', mtime=0) as target:
                    for line in source:
                        row = json.loads(line)
                        if float(row['eligibility_score']) < 0.75:
                            continue
                        if bucket(row['posting_key']) in range(1, 48):
                            target.write(line)
                            lines.update(line)
                            count += 1
            if count != selection['output_rows'] or lines.hexdigest() != selection['output_lines_sha256']:
                raise ValueError('Selected posting count or content differs from Mac manifest')
            os.replace(temporary, DEST)
        finally:
            temporary.unlink(missing_ok=True)
    else:
        count, lines = inspect_selected(DEST)
        if count != selection['output_rows'] or lines != selection['output_lines_sha256']:
            raise ValueError('Existing A40 input differs from selection manifest')
    package['input_sha256'] = sha256(DEST)
    temporary = PACKAGE.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(package, indent=2) + '\n')
    os.replace(temporary, PACKAGE)
    (ROOT / 'input.sha256').write_text(package['input_sha256'] + '  retained.jsonl.gz\n')
    print(json.dumps({'selected_rows': count, 'input_sha256': package['input_sha256']}))


if __name__ == '__main__':
    main()
