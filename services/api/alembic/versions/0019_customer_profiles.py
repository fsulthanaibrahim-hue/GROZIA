"""customer profiles: contact details on customers

Adds optional contact columns to the existing customers table (no new table; name and phone are reused as the
customer's full name and mobile number): email, address, city, state, country, postal_code, date_of_birth, notes,
and updated_at. Existing customers keep every value they had; the new columns start empty (NULL).

CHECK constraints back up the API validation. The name and phone checks are added NOT VALID so a database that
already holds an older non-conforming row still upgrades; Postgres enforces them on every new or changed row.

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-27 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0019'
down_revision: Union[str, Sequence[str], None] = '0018'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = [
    sa.Column('email', sa.String(length=254), nullable=True),
    sa.Column('address', sa.String(length=300), nullable=True),
    sa.Column('city', sa.String(length=100), nullable=True),
    sa.Column('state', sa.String(length=100), nullable=True),
    sa.Column('country', sa.String(length=100), nullable=True),
    sa.Column('postal_code', sa.String(length=10), nullable=True),
    sa.Column('date_of_birth', sa.Date(), nullable=True),
    sa.Column('notes', sa.String(length=1000), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
]

CHECKS = {
    'ck_customers_email_format':
        "email IS NULL OR (email = lower(email) AND email ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$')",
    'ck_customers_postal_code_format': "postal_code IS NULL OR postal_code ~ '^[A-Za-z0-9][A-Za-z0-9 -]{1,9}$'",
    'ck_customers_india_pin': "country IS DISTINCT FROM 'India' OR postal_code IS NULL OR postal_code ~ '^[1-9][0-9]{5}$'",
    'ck_customers_dob': "date_of_birth IS NULL OR date_of_birth >= DATE '1900-01-01'",
    'ck_customers_details_not_blank':
        "NULLIF(btrim(address), '') IS NOT DISTINCT FROM address AND NULLIF(btrim(city), '') IS NOT DISTINCT FROM city"
        " AND NULLIF(btrim(state), '') IS NOT DISTINCT FROM state AND NULLIF(btrim(country), '') IS NOT DISTINCT FROM country"
        " AND NULLIF(btrim(notes), '') IS NOT DISTINCT FROM notes",
}

LEGACY_CHECKS = {  # columns that already hold data: enforced from now on, existing rows are not re-checked
    'ck_customers_name_not_blank': "btrim(name) <> ''",
    'ck_customers_phone_format': "phone IS NULL OR phone ~ '^[6-9][0-9]{9}$'",
}


def upgrade() -> None:
    for col in COLUMNS:
        op.add_column('customers', col)
    for name, cond in CHECKS.items():
        op.create_check_constraint(name, 'customers', cond)
    for name, cond in LEGACY_CHECKS.items():
        op.execute(f"ALTER TABLE customers ADD CONSTRAINT {name} CHECK ({cond}) NOT VALID")
    op.create_index('ix_customers_email', 'customers', ['email'])


def downgrade() -> None:
    op.drop_index('ix_customers_email', table_name='customers')
    for name in [*LEGACY_CHECKS, *CHECKS]:
        op.drop_constraint(name, 'customers', type_='check')
    for col in reversed(COLUMNS):
        op.drop_column('customers', col.name)
