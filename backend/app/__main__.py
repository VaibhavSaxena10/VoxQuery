"""Run with:  python -m app   (from the backend folder)"""
import logging
import sys

import uvicorn

from .auth import check_auth_settings
from .config import get_settings

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

if __name__ == "__main__":
    s = get_settings()
    try:
        check_auth_settings(s)
    except RuntimeError as e:
        sys.exit(str(e))
    if s.auth_mode == "local" and s.host not in LOCAL_HOSTS:
        sys.exit(f"Refusing to listen on {s.host} with AUTH_MODE=local: without sign-in, VoxQuery only runs "
                 "on localhost. Set AUTH_MODE=google (see .env.example) to serve it to other machines.")
    # proxy_headers: behind Cloud Run's HTTPS front end, trust its X-Forwarded-Proto so URLs stay https
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    uvicorn.run("app.main:app", host=s.host, port=s.port, reload="--reload" in sys.argv,
                proxy_headers=True, forwarded_allow_ips="*" if s.auth_mode == "google" else "127.0.0.1")
