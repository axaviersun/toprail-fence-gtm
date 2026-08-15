#!/usr/bin/env python3
"""Launch the FenceGTM API + dashboard.

    python3 run_server.py            # http://127.0.0.1:8000
    PORT=9000 python3 run_server.py  # custom port
"""
import os
import warnings

try:
    from urllib3.exceptions import NotOpenSSLWarning
    warnings.filterwarnings("ignore", category=NotOpenSSLWarning)
except Exception:
    pass

import uvicorn

from fence_gtm.api import create_app


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")
    app = create_app()
    print("TopRail FenceGTM dashboard -> http://{}:{}".format(host, port))
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
