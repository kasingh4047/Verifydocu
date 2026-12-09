import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def migrated_template(tmp_path_factory) -> Path:
    """A database migrated to head once per test session; tests copy it.

    Migrations themselves are exercised by test_foundation and test_migration_*.
    """
    path = tmp_path_factory.mktemp("template") / "template.db"
    env = {**os.environ, "DOCUVERIFY_DATABASE_URL": f"sqlite:///{path.as_posix()}", "DOCUVERIFY_ENVIRONMENT": "development"}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR, env=env, check=True, capture_output=True)
    return path
