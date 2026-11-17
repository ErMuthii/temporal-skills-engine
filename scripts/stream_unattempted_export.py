"""Stream all unattempted A40 postings into structured-chat recovery batches."""

import argparse
import gzip
import json
from pathlib import Path

import structured_extraction_chat as recovery


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--provider', choices=['chatgpt', 'groq'], required=True)
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('--input', type=Path, default=recovery.DEFAULT_INPUT)
    parser.add_argument('--package', type=Path, default=recovery.DEFAULT_PACKAGE)
    parser.add_argument('--output', type=Path, default=recovery.DEFAULT_OUTPUT)
    parser.add_argument('--max-chars', type=int, default=12000)
    args = parser.parse_args()

    statuses, part_count = recovery.statuses_from_run(args.run_dir)
    lane = args.output / args.provider
    lane.mkdir(parents=True, exist_ok=True)
    already = recovery.accepted_keys(lane)
    exported = recovery.exported_keys(lane)
    prompt = (args.package / 'system-prompt.txt').read_text()
    schema = json.loads((args.package / 'job-extraction.schema.json').read_text())
    input_sha256 = recovery.digest(args.input)
    schema_sha256 = recovery.digest(args.package / 'job-extraction.schema.json')
    existing = sorted(lane.glob('batch-*.mapping.json'))
    next_number = max((int(path.stem.split('.')[0].split('-')[1]) for path in existing), default=0) + 1
    written = []
    chunk = []

    def write_chunk(items, number):
        batch_id = f'batch-{number:04d}'
        prompt_path = lane / f'{batch_id}.md'
        prompt_path.write_text(recovery.make_prompt(
            batch_id, [(f'P{i}', row) for i, (_, row) in enumerate(items, 1)],
            prompt, schema, args.max_chars))
        mapping = {
            'version': 'structured-chat-recovery/v1', 'batch_id': batch_id,
            'provider': args.provider, 'input_sha256': input_sha256,
            'schema_sha256': schema_sha256, 'prompt_sha256': recovery.digest(prompt_path),
            'max_chars': args.max_chars,
            'items': {f'P{i}': {'key': key, 'posting_key': row['posting_key']}
                      for i, (key, row) in enumerate(items, 1)},
        }
        recovery.save_json(lane / f'{batch_id}.mapping.json', mapping)
        written.append(prompt_path.name)

    with gzip.open(args.input, 'rt') as stream:
        for line in stream:
            row = json.loads(line)
            key = recovery.identity(row)
            eligible = (statuses.get(key) is None
                        and 1 <= recovery.a40_bucket(row['posting_key']) <= 47
                        and recovery.provider_for(row['posting_key']) == args.provider
                        and key not in already and key not in exported)
            if not eligible:
                continue
            chunk.append((key, row))
            if len(chunk) == 3:
                write_chunk(chunk, next_number + len(written))
                exported.update(key for key, _ in chunk)
                chunk = []
                if len(written) % 1000 == 0:
                    print(json.dumps({'provider': args.provider, 'exported_postings': len(written) * 3,
                                      'batches_written': len(written)}, ensure_ascii=False), flush=True)
    if chunk:
        write_chunk(chunk, next_number + len(written))
    summary = {'provider': args.provider, 'a40_parts_read': part_count,
               'candidate_mode': 'unattempted', 'exported_postings': sum(
                   len(json.loads((lane / name.replace('.md', '.mapping.json')).read_text())['items'])
                   for name in written),
               'batches': len(written), 'folder': str(lane)}
    recovery.save_json(lane / 'export-summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
