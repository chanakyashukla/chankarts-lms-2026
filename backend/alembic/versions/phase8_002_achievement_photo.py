"""Add achievements.photo_stored_name — the celebration photo of the
student holding their certificate, served as a bundled static asset
(frontend/assets/achievement-photos/) so it survives redeploys.

Purely additive and nullable; no existing row is touched.

Revision ID: phase8_002
Revises: phase8_001
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "phase8_002"
down_revision: Union[str, None] = "phase8_001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    exists = bind.execute(sa.text(
        "SELECT COUNT(*) FROM information_schema.columns "
        "WHERE table_name='achievements' AND column_name='photo_stored_name'"
    )).scalar()
    if not exists:
        op.add_column("achievements",
                      sa.Column("photo_stored_name", sa.String(length=80), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    exists = bind.execute(sa.text(
        "SELECT COUNT(*) FROM information_schema.columns "
        "WHERE table_name='achievements' AND column_name='photo_stored_name'"
    )).scalar()
    if exists:
        op.drop_column("achievements", "photo_stored_name")
