"""Loopback-only local development server."""

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "cabinet_app.webhook:app", host="127.0.0.1", port=8789, access_log=False
    )
