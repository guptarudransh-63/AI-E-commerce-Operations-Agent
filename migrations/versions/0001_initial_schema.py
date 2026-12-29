"""Initial schema for AI E-commerce Operations Control Tower.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-30
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    from backend.database import Base
    from backend import models  # noqa: F401

    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    from backend.database import Base
    from backend import models  # noqa: F401

    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
