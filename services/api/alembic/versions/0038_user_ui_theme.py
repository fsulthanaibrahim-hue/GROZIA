"""per-user interface theme (Light / Dark)

* users.ui_theme: each person's own choice of the black & white Light or Dark theme. Every existing account starts on
  'light' (what everyone sees today). It is a display preference only: no business record is touched.

Additive only: one new column with a default; no existing value changes.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-06 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0038'
down_revision: Union[str, Sequence[str], None] = '0037'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('ui_theme', sa.String(10), nullable=False, server_default='light'))
    op.create_check_constraint('ck_users_ui_theme', 'users', "ui_theme IN ('light', 'dark')")


def downgrade() -> None:
    op.drop_constraint('ck_users_ui_theme', 'users', type_='check')
    op.drop_column('users', 'ui_theme')
