"""product image URLs (replace uploaded photos)

products.image_url  - the product photo as a web address (http/https), shown by the browser; NULL = no photo.
products.image_key  - dropped: uploaded photos are no longer used (no product had one when this ran; the
                      migration refuses to run if any still does, so nothing is lost silently).

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-27 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0016'
down_revision: Union[str, Sequence[str], None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    used = op.get_bind().execute(sa.text("SELECT count(*) FROM products WHERE image_key IS NOT NULL")).scalar()
    if used:
        raise RuntimeError(f"{used} product(s) still have an uploaded photo; move them to image URLs before upgrading.")
    op.add_column('products', sa.Column('image_url', sa.String(length=2048), nullable=True))
    op.drop_column('products', 'image_key')


def downgrade() -> None:
    op.add_column('products', sa.Column('image_key', sa.String(length=64), nullable=True))
    op.drop_column('products', 'image_url')
