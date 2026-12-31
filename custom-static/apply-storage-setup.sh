#!/bin/bash
# ==============================================================================
# Infinitystack (Harvester) External Storage Setup Auto-Deployment Launcher
# Uses embedded Python + kubernetes SDK (/opt/storage-setup/bootstrap.py) so it
# does not require kubectl inside the Harvester container image.
# ==============================================================================
(
  PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    /opt/storage-setup/operator-venv/bin/python3 /opt/storage-setup/bootstrap.py
) &
