"""Keep import-time application defaults isolated from workspace data."""

import os

os.environ["MARKETWORLD_DATABASE_PATH"] = ":memory:"
