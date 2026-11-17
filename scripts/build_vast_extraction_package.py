"""Build a small, credential-free deployment package from the frozen contract."""
import json
import shutil
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data/processed/extraction_planning/vast-package"
PLAN = ROOT / "data/processed/extraction_planning/archive-a116a630"
inventory = json.loads((PLAN / "inventory.json").read_text())
DEST.mkdir(parents=True, exist_ok=True)
for name in ("system-prompt.txt", "job-extraction.schema.json"):
    shutil.copyfile(PLAN / name, DEST / name)
shutil.copyfile(ROOT / "backend/src/skillgap/market/extraction_gpu.py", DEST / "extract.py")
for source in (ROOT / "scripts/vast").iterdir():
    if source.is_file():
        shutil.copyfile(source, DEST / source.name)
shutil.copyfile(ROOT / "docs/vast-extraction-setup.md", DEST / "README.md")
manifest = {
    "input_rows": inventory["counts"]["retained"]["rows"],
    "input_sha256": inventory["archive_sha256"]["retained"],
    "engine": "llama.cpp",
    "engine_revision": "8642541b255bfb5dc39cd351a178be09013a55d6",
    "cuda_toolkit": "12.4.1", "cuda_architecture": "86",
    "model": {"repository": "unsloth/Qwen3.5-4B-GGUF",
              "revision": "e87f176479d0855a907a41277aca2f8ee7a09523",
              "file": "Qwen3.5-4B-Q8_0.gguf", "quantization": "Q8_0",
              "sha256": "10cc391b403021dd11c614679d2fd92f611c3681d29e29651b717316965d61e1"},
}
(DEST / "package.json").write_text(json.dumps(manifest, indent=2) + "\n")
(DEST / "input.sha256").write_text(manifest["input_sha256"] + "  retained.jsonl.gz\n")
archive = DEST.parent / "vast-extraction-package.tar.gz"
with tarfile.open(archive, "w:gz") as bundle:
    for path in sorted(DEST.iterdir()):
        if path.is_file():
            bundle.add(path, arcname=path.name)
print(archive)
