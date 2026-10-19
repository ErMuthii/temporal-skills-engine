"""Verify Drive transfer chunks and reconstruct a frozen public corpus locally."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def assemble_chunks(
    corpus: Path, folder: str, expected_name: str, expected_sha256: str | None = None
) -> tuple[Path, int]:
    chunks = corpus / folder
    transfer = json.loads((chunks / "chunks.json").read_text())
    if transfer["source_name"] != expected_name:
        raise ValueError("Unexpected transfer artifact")
    parts = transfer["parts"]
    if not parts or any(
        part["name"] != f"part-{index:03d}.bin"
        or not re.fullmatch(r"[a-f0-9]{64}", part["sha256"])
        for index, part in enumerate(parts)
    ):
        raise ValueError("Invalid or unordered transfer parts")
    output_path = corpus / expected_name
    if output_path.exists():
        if sha256_file(output_path) != transfer["source_sha256"]:
            raise ValueError("Existing compressed artifact differs from its checksum")
    else:
        temporary = output_path.with_suffix(output_path.suffix + ".assembling")
        digest = hashlib.sha256()
        size = 0
        with temporary.open("wb") as output:
            for part in parts:
                source = chunks / part["name"]
                if source.stat().st_size != part["bytes"] or sha256_file(source) != part["sha256"]:
                    raise ValueError(f"Transfer part failed verification: {part['name']}")
                with source.open("rb") as input_file:
                    for block in iter(lambda: input_file.read(1024 * 1024), b""):
                        output.write(block)
                        digest.update(block)
                        size += len(block)
        if size != transfer["total_bytes"] or digest.hexdigest() != transfer["source_sha256"]:
            raise ValueError("Reconstructed compressed artifact checksum mismatch")
        os.replace(temporary, output_path)
    if expected_sha256 and sha256_file(output_path) != expected_sha256:
        raise ValueError("Reconstructed artifact differs from the frozen corpus manifest")
    return output_path, len(parts)


def assemble(corpus: Path) -> dict[str, str | int]:
    manifest = json.loads((corpus / "manifest.json").read_text())
    compressed, part_count = assemble_chunks(
        corpus, "transfer-chunks", "postings.transfer.jsonl.gz"
    )
    postings = corpus / "postings.jsonl"
    if postings.exists():
        if sha256_file(postings) != manifest["postings_sha256"]:
            raise ValueError("Existing postings file differs from frozen manifest")
    else:
        temporary = postings.with_suffix(postings.suffix + ".assembling")
        digest = hashlib.sha256()
        with gzip.open(compressed, "rb") as input_file, temporary.open("wb") as output:
            for block in iter(lambda: input_file.read(1024 * 1024), b""):
                output.write(block)
                digest.update(block)
        if digest.hexdigest() != manifest["postings_sha256"]:
            raise ValueError("Decompressed postings checksum differs from frozen manifest")
        os.replace(temporary, postings)
    return {
        "corpus_id": manifest["corpus_id"],
        "posting_count": manifest["posting_count"],
        "chunks": part_count,
        "compressed_bytes": compressed.stat().st_size,
        "postings_bytes": postings.stat().st_size,
        "postings_sha256": manifest["postings_sha256"],
    }


def assemble_sidecar(corpus: Path) -> dict[str, str | int]:
    manifest = json.loads((corpus / "manifest.json").read_text())
    sidecar, part_count = assemble_chunks(
        corpus,
        "transfer-chunks-extractions",
        "extractions.jsonl.gz",
        manifest["extractions_sha256"],
    )
    return {
        "corpus_id": manifest["corpus_id"],
        "chunks": part_count,
        "sidecar_bytes": sidecar.stat().st_size,
        "extractions_sha256": manifest["extractions_sha256"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--sidecar", action="store_true")
    args = parser.parse_args()
    print(json.dumps(assemble_sidecar(args.corpus) if args.sidecar else assemble(args.corpus),
                     indent=2))
