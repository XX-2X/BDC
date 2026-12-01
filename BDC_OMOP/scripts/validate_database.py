"""Run the database checks against the existing bdc_omop database.

This does not create the database, reload Athena, or change clinical rows.
The password comes from the environment and is not stored.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from postgres_load import validate_existing

if __name__ == "__main__":
    sys.exit(validate_existing())
