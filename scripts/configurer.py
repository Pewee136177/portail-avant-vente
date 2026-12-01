"""Initialise la configuration privée, sans écraser un fichier existant."""

import os
import secrets
from pathlib import Path

target = Path(__file__).resolve().parents[1] / ".env"
try:
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    print("Configuration existante conservée.")
else:
    with os.fdopen(fd, "w") as stream:
        stream.write("AV_SECRET_KEY=" + secrets.token_urlsafe(55) + "\n")
        for name in ("POSTGRES_PASSWORD", "AV_APP_PASSWORD", "AV_MIGRATION_PASSWORD"):
            stream.write(name + "=" + secrets.token_hex(32) + "\n")
        stream.write(
            "AV_ALLOWED_HOSTS=localhost,127.0.0.1,[::1]\nAV_HTTPS=0\nAV_TRUSTED_ORIGINS=\nAV_BIND=127.0.0.1\nAV_PORT=8080\n"
        )
    print("Configuration privée créée dans .env.")
