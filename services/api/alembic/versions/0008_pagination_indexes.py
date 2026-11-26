"""pagination indexes

Indexes for the sort/filter paths of the paginated lists that had none:
  products       (is_active, name)        billing catalogue, sorted by name
  products       (category)               catalogue category filter and chip counts
  complaints     (status)                 status filter and per-status counts
  customers      (name)                   credit accounts, sorted by name
  return_requests(requested_by, created_at)  a cashier's own requests, newest first
  notifications  (user_id, created_at)    all notifications, newest first
Additive only; no data changes.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-24 14:30:00

"""
from typing import Sequence, Union

from alembic import op

revision: str = '0008'
down_revision: Union[str, Sequence[str], None] = '0007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES = [
    ("ix_products_active_name", "products", ["is_active", "name"]),
    ("ix_products_category", "products", ["category"]),
    ("ix_complaints_status", "complaints", ["status"]),
    ("ix_customers_name", "customers", ["name"]),
    ("ix_return_requests_requester_created", "return_requests", ["requested_by", "created_at"]),
    ("ix_notifications_user_created", "notifications", ["user_id", "created_at"]),
]


def upgrade() -> None:
    for name, table, cols in INDEXES:
        op.create_index(name, table, cols)


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
