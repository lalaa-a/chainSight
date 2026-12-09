"""Database access. Explicit SQL only (backend-design §11); the schema lives in migrations/."""

from .engine import create_engine

__all__ = ["create_engine"]
