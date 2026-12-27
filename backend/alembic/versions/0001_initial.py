"""initial schema — farm schema + all tables (SPEC §2)

Revision ID: 0001
Revises:
Create Date: 2026-12-26

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create the `farm` schema (idempotent) and all tables from the models metadata.
    from app.models import Base

    op.execute("CREATE SCHEMA IF NOT EXISTS farm")
    Base.metadata.create_all(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    from app.models import Base

    Base.metadata.drop_all(bind=op.get_bind())
    op.execute("DROP SCHEMA IF EXISTS farm")