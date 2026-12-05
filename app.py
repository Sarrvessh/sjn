"""Vercel ASGI entry point. Secrets are supplied by Vercel at runtime."""

import os

from fastapi.responses import RedirectResponse

from sjn_grammar.server import ServerConfig, create_app

password = os.environ.get("SJN_ACCESS_PASSWORD", "")
if not password:
    raise RuntimeError("SJN_ACCESS_PASSWORD must be configured")

app = create_app(
    {},
    config=ServerConfig(
        playground=True,
        prometheus=False,
        access_password=password,
    ),
)


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/playground/")
