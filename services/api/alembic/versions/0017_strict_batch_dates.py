"""batch dates: expiry strictly after manufacturing

ck_stock_batches_dates was  manufactured_on <= expires_on  (same day allowed); now  manufactured_on < expires_on.
Either date may still be missing. Existing rows are never changed: if any row breaks the new rule the migration stops
and lists them, so they can be corrected first (a NOT VALID constraint is not an option: Postgres re-checks a row on
every UPDATE, so a sale taking units from such a batch would start failing).

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-27 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0017'
down_revision: Union[str, Sequence[str], None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STRICT = "manufactured_on IS NULL OR expires_on IS NULL OR manufactured_on < expires_on"
OLD = "manufactured_on IS NULL OR expires_on IS NULL OR manufactured_on <= expires_on"


def upgrade() -> None:
    bad = op.get_bind().execute(sa.text(
        "SELECT id, batch_number, manufactured_on, expires_on FROM stock_batches "
        "WHERE manufactured_on IS NOT NULL AND expires_on IS NOT NULL AND manufactured_on >= expires_on ORDER BY id")).fetchall()
    if bad:
        rows = "; ".join(f"batch #{r.id} {r.batch_number}: mfg {r.manufactured_on}, expiry {r.expires_on}" for r in bad)
        raise RuntimeError(f"{len(bad)} batch(es) have an expiry date that is not after the manufacturing date: {rows}. "
                           "Correct them (Inventory > Expiry & batches > Edit) and run the upgrade again.")
    op.drop_constraint('ck_stock_batches_dates', 'stock_batches', type_='check')
    op.create_check_constraint('ck_stock_batches_dates', 'stock_batches', STRICT)


def downgrade() -> None:
    op.drop_constraint('ck_stock_batches_dates', 'stock_batches', type_='check')
    op.create_check_constraint('ck_stock_batches_dates', 'stock_batches', OLD)
