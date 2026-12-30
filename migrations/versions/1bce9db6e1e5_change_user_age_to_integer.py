"""Change user.age from BIGINT to INTEGER."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "1bce9db6e1e5"
down_revision: str | None = "8dc3f35ac11c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("user", "age", type_=sa.Integer(), existing_type=sa.BigInteger(), existing_nullable=False)


def downgrade() -> None:
    op.alter_column("user", "age", type_=sa.BigInteger(), existing_type=sa.Integer(), existing_nullable=False)
