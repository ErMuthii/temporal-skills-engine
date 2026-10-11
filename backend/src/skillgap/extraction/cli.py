"""Local-only database import and baseline experiment entry points."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from skillgap.core.config import settings
from skillgap.database.session import SessionFactory, engine
from skillgap.extraction.engine import ModelUnavailable
from skillgap.extraction.evaluation import evaluate_baselines
from skillgap.services.import_vacancies import import_verified


async def _import(data_root: Path) -> None:
    try:
        async with SessionFactory() as session:
            print(json.dumps(await import_verified(session, data_root), indent=2))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["import", "evaluate"])
    parser.add_argument("--data-root", type=Path, default=settings.annotation_data_root)
    args = parser.parse_args()
    try:
        if args.command == "import":
            asyncio.run(_import(args.data_root))
        else:
            evaluate_baselines(args.data_root)
    except (ValueError, FileNotFoundError, ModelUnavailable) as error:
        print(f"Workflow failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error


if __name__ == "__main__":
    main()
