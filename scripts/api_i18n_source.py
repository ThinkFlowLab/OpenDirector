#!/usr/bin/env python3
"""Print the API English source catalog and critical error codes for i18n checks."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (ROOT / "packages" / "core" / "src", ROOT / "apps" / "api" / "src"):
    path = str(entry)
    while path in sys.path:
        sys.path.remove(path)
    sys.path.insert(0, path)

from opendirector_api.community_i18n import CRITICAL_ERROR_CODES
from opendirector_api.localization import english_source_catalog


def main() -> None:
    print(
        json.dumps(
            {
                "source": english_source_catalog(),
                "critical": sorted(CRITICAL_ERROR_CODES),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
