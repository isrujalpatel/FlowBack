"""Entry point for Render deployment of FlowBack Cloud API."""

from __future__ import annotations

from cloud.app import create_cloud_app

app = create_cloud_app()
