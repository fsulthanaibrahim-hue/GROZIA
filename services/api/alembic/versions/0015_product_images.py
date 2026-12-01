"""product images

Additive only: products.image_key - the stored file name of the product's photo (uploads/products/<key>), or NULL when
the product has no image. The file itself lives in persistent storage (UPLOAD_DIR), never in the database.

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-26 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0015'
down_revision: Union[str, Sequence[str], None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('products', sa.Column('image_key', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('products', 'image_key')
