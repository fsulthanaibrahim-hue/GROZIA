"""owner administration: staff accounts, structured audit log, business settings

users            full_name, is_active (deactivation instead of deletion), created_at, last_login_at, token_version
                 (a password reset or deactivation ends every existing session), deactivation details; a CHECK on the
                 four roles and a unique index on lower(email) so one address cannot have two logins
audit_log        user_id, role, module, entity_type / entity_id, old_value / new_value (JSONB), reason; indexes for the
                 Audit Logs page; a trigger that refuses UPDATE and DELETE, so the log is append-only for everyone
business_settings  one row (id = 1): business profile, hours, tax display, invoice text, payment methods

Additive only: existing users stay active, existing audit entries keep every value (new columns empty).

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-28 14:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0021'
down_revision: Union[str, Sequence[str], None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('full_name', sa.String(length=120), nullable=True))
    op.add_column('users', sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column('users', sa.Column('created_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('token_version', sa.Integer(), server_default='0', nullable=False))
    op.add_column('users', sa.Column('deactivated_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('deactivated_by', sa.Integer(), nullable=True))
    op.add_column('users', sa.Column('deactivation_reason', sa.String(length=300), nullable=True))
    op.create_foreign_key('fk_users_deactivated_by', 'users', 'users', ['deactivated_by'], ['id'])
    op.create_check_constraint('ck_users_role', 'users', "role IN ('Owner', 'Store Manager', 'Accountant', 'Cashier')")
    op.create_check_constraint('ck_users_deactivation', 'users', 'is_active OR deactivated_at IS NOT NULL')
    op.create_index('uq_users_email_lower', 'users', [sa.text('lower(email)')], unique=True)

    op.add_column('audit_log', sa.Column('user_id', sa.Integer(), nullable=True))
    op.add_column('audit_log', sa.Column('role', sa.String(length=30), nullable=True))
    op.add_column('audit_log', sa.Column('module', sa.String(length=30), nullable=True))
    op.add_column('audit_log', sa.Column('entity_type', sa.String(length=40), nullable=True))
    op.add_column('audit_log', sa.Column('entity_id', sa.String(length=40), nullable=True))
    op.add_column('audit_log', sa.Column('old_value', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('audit_log', sa.Column('new_value', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('audit_log', sa.Column('reason', sa.String(length=500), nullable=True))
    op.create_foreign_key('fk_audit_log_user_id', 'audit_log', 'users', ['user_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_audit_log_created', 'audit_log', ['created_at'])
    op.create_index('ix_audit_log_module_created', 'audit_log', ['module', 'created_at'])
    op.create_index('ix_audit_log_user_created', 'audit_log', ['user_email', 'created_at'])
    # Existing entries: their module (from the action name, same rules as new entries) and the account they belong to.
    # Done before the append-only trigger exists; the role at the time is not known, so it stays empty.
    from app.services.audit import module_for
    conn = op.get_bind()
    for (action,) in conn.execute(sa.text("SELECT DISTINCT action FROM audit_log")).all():
        conn.execute(sa.text("UPDATE audit_log SET module = :m WHERE action = :a"), {"m": module_for(action), "a": action})
    conn.execute(sa.text("UPDATE audit_log a SET user_id = u.id FROM users u WHERE u.email = a.user_email"))
    op.execute("""
        CREATE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only: entries cannot be changed or deleted';
        END $$;
        CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
            FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
    """)

    op.create_table(
        'business_settings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('profile', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('hours', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('tax', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('invoice', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('payments', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.CheckConstraint('id = 1', name='ck_business_settings_single_row'),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('business_settings')
    op.execute("DROP TRIGGER audit_log_append_only ON audit_log; DROP FUNCTION audit_log_append_only();")
    op.drop_index('ix_audit_log_user_created', table_name='audit_log')
    op.drop_index('ix_audit_log_module_created', table_name='audit_log')
    op.drop_index('ix_audit_log_created', table_name='audit_log')
    op.drop_constraint('fk_audit_log_user_id', 'audit_log', type_='foreignkey')
    for col in ('reason', 'new_value', 'old_value', 'entity_id', 'entity_type', 'module', 'role', 'user_id'):
        op.drop_column('audit_log', col)
    op.drop_index('uq_users_email_lower', table_name='users')
    op.drop_constraint('ck_users_deactivation', 'users', type_='check')
    op.drop_constraint('ck_users_role', 'users', type_='check')
    op.drop_constraint('fk_users_deactivated_by', 'users', type_='foreignkey')
    for col in ('deactivation_reason', 'deactivated_by', 'deactivated_at', 'token_version', 'last_login_at', 'created_at',
                'is_active', 'full_name'):
        op.drop_column('users', col)
