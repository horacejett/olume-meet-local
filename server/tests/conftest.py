"""Load the test DB before any test module can cache production configuration."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_temporary = tempfile.TemporaryDirectory(prefix="olume-tests-")
os.environ.update(
    SQLITE_DB_PATH=":memory:", UPLOAD_DIR=_temporary.name,
    SECRET_KEY="test-secret-" * 4, JWT_SECRET_KEY="test-jwt-" * 4,
    VOLC_ASR_ENABLED="0", VOLC_REALTIME_ENABLED="0", REALTIME_TRANSCRIPTION_ALLOWED="1", REALTIME_TRANSCRIPTION_DEFAULT="1",
    RECOGNITION_ENGINE_DEFAULT="local",
)
os.environ["RUNTIME_SETTINGS_PATH"] = str(Path(_temporary.name) / "model_runtime_settings.json")
os.environ["HOTWORD_CONFIG_PATH"] = str(Path(_temporary.name) / "hotword_lists.json")
import config  # noqa: E402

assert config.Config.SQLALCHEMY_DATABASE_URI == "sqlite:///:memory:"
config.DevelopmentConfig.SQLALCHEMY_ECHO = False
