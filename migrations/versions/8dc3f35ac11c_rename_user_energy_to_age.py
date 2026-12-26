"""rename user energy to age

Revision ID: 8dc3f35ac11c
Revises: a277902a834b
Create Date: 2026-12-26 01:19:27.062051

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8dc3f35ac11c"
down_revision: str | None = "a277902a834b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("user", "energy", new_column_name="age", existing_type=sa.BigInteger(), existing_nullable=False)


def downgrade() -> None:
    op.alter_column("user", "age", new_column_name="energy", existing_type=sa.BigInteger(), existing_nullable=False)
