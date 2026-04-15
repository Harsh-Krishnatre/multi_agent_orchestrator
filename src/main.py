"""
FastAPI application entrypoint.

All lifecycle logic lives in utils/app/startup.py.
All app wiring lives in utils/app/factory.py.
All logging setup lives in utils/app/logging.py.
"""
import os
import sys
from pathlib import Path

# Put src/ on the path so that services/, tasks/, config/ etc. resolve correctly.
# Put repo root on the path so that utils/ resolves correctly.
_src = Path(__file__).parent
_root = _src.parent
sys.path.insert(0, str(_src))
sys.path.insert(0, str(_root))

from utils.app.logging import configure_logging
from utils.app.startup import load_environment, lifespan
from utils.app.factory import create_app

logger = configure_logging()
load_environment()

app = create_app(lifespan)

if __name__ == "__main__":
    import uvicorn
    # reload is for development only — disable in production
    _reload = os.getenv("UVICORN_RELOAD", "false").lower() == "true"
    uvicorn.run("main:app", host="0.0.0.0", port=8010, reload=_reload, log_level="info")


