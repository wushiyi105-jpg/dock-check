import os
import tempfile
from pathlib import Path

os.environ.setdefault("DOCK_CHECK_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
