"""Run with:  python -m app   (from the backend folder)"""
import sys

import uvicorn

from .config import get_settings

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

if __name__ == "__main__":
    s = get_settings()
    if s.host not in LOCAL_HOSTS:
        sys.exit(f"Refusing to listen on {s.host}: VoxQuery has no login yet, so it only runs on localhost.")
    uvicorn.run("app.main:app", host=s.host, port=s.port, reload="--reload" in sys.argv)
