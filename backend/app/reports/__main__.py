"""Print the current research catalog without modifying the archive."""

import json

from .catalog import CATALOG
from .store import describe, read_report


def main():
    for spec in CATALOG:
        try:
            record = describe(spec, read_report(spec, spec.path))
        except (RuntimeError, FileNotFoundError) as exc:
            record = {"name": spec.name, "error": str(exc)}
        print(json.dumps(record, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
