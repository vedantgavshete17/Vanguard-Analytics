import os
import secrets
import tempfile

state = tempfile.TemporaryDirectory()
for key in list(os.environ):
    if key.startswith(("VANGUARD_", "KITE_")) or key in ("PORT", "DATABASE_URL"):
        del os.environ[key]
os.environ.update(
    PYTHON_DOTENV_DISABLED="1",
    VANGUARD_DEMO_STATE_DIR=state.name,
    VANGUARD_DEMO_PASSWORD=secrets.token_urlsafe(),
)
