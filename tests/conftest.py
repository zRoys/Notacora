import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("ESCRIBA_HOME", tempfile.mkdtemp(prefix="escriba-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
