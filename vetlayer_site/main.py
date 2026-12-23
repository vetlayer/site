"""ASGI entry point: `uvicorn vetlayer_site.main:app`."""

from vetlayer_site.app import create_app
from vetlayer_site.settings import Settings

app = create_app(Settings.from_env())
