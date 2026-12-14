import os
import secrets


class Config:
    DEBUG = False
    TESTING = False
    MAX_CONTENT_LENGTH = 6 * 1024 * 1024
    RATELIMIT_STORAGE_URI = "memory://"
    SECRET_KEY = None
    MAX_FORM_MEMORY_SIZE = 64 * 1024

    @staticmethod
    def apply(app):
        demo_mode = os.getenv("CAMPO_DEMO", "1") == "1"
        secret = os.getenv("SECRET_KEY")
        if (secret and len(secret.encode("utf-8")) < 32) or (not demo_mode and not secret):
            raise RuntimeError("Configure SECRET_KEY com pelo menos 32 bytes aleatórios.")
        app.config.update(
            DEMO_MODE=demo_mode,
            TRUSTED_HOSTS=["127.0.0.1", "localhost", "[::1]"] if demo_mode else None,
            SECRET_KEY=secret or secrets.token_urlsafe(48),
            SQLALCHEMY_DATABASE_URI=os.getenv(
                "DATABASE_URL",
                "sqlite:///campo-digital-demo.db" if demo_mode else "sqlite:///campodigital.db",
            ),
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
