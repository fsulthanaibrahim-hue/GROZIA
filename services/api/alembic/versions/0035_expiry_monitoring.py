"""automatic expiry monitoring (Celery Beat): expiry alerts per batch and location, email opt-in, job run log

alerts gains dedupe_key (one alert per batch + location + level + expiry date: a rerun or retry adds nothing),
location_id, alert_level and details (the batch's product, quantity, dates, cost and selling price at the time).
users.email_expiry_alerts: a user chooses to also get expiry alerts by email (off by default).
alert_emails: one row per alert and recipient, so an alert is never emailed to the same person twice.
job_runs: every run of a scheduled / manual job with its result, so execution can be verified.
Additive only: no existing row changes.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-05 15:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0035'
down_revision: Union[str, Sequence[str], None] = '0034'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LEVELS = "('expiry_2_days', 'expiry_1_day', 'expires_today', 'expired')"


def upgrade() -> None:
    op.add_column('alerts', sa.Column('dedupe_key', sa.String(160), nullable=True))
    op.add_column('alerts', sa.Column('location_id', sa.Integer(), sa.ForeignKey('stock_locations.id'), nullable=True))
    op.add_column('alerts', sa.Column('alert_level', sa.String(20), nullable=True))
    op.add_column('alerts', sa.Column('details', postgresql.JSONB(), nullable=True))
    op.create_unique_constraint('uq_alerts_dedupe_key', 'alerts', ['dedupe_key'])
    op.create_check_constraint('ck_alerts_level', 'alerts', f"alert_level IS NULL OR alert_level IN {LEVELS}")
    op.create_index('ix_alerts_type_level', 'alerts', ['alert_type', 'alert_level'])

    op.add_column('users', sa.Column('email_expiry_alerts', sa.Boolean(), nullable=False, server_default=sa.false()))

    op.create_table(
        'alert_emails',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('alert_id', sa.Integer(), sa.ForeignKey('alerts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('recipient', sa.String(254), nullable=False),
        sa.Column('status', sa.String(10), nullable=False, server_default='queued'),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('message_id', sa.String(255), nullable=True),
        sa.Column('last_error', sa.String(500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('alert_id', 'user_id', name='uq_alert_emails_alert_user'),
        sa.CheckConstraint("status IN ('queued', 'sending', 'sent', 'failed', 'skipped')", name='ck_alert_emails_status'),
    )

    op.create_table(
        'job_runs',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('job', sa.String(60), nullable=False),
        sa.Column('trigger', sa.String(10), nullable=False),
        sa.Column('task_id', sa.String(80), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.String(10), nullable=False, server_default='running'),
        sa.Column('result', postgresql.JSONB(), nullable=True),
        sa.Column('error', sa.String(1000), nullable=True),
        sa.Column('started_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.CheckConstraint("trigger IN ('beat', 'manual', 'worker')", name='ck_job_runs_trigger'),
        sa.CheckConstraint("status IN ('running', 'succeeded', 'failed')", name='ck_job_runs_status'),
    )
    op.create_index('ix_job_runs_job_started', 'job_runs', ['job', 'started_at'])


def downgrade() -> None:
    op.drop_index('ix_job_runs_job_started', 'job_runs')
    op.drop_table('job_runs')
    op.drop_table('alert_emails')
    op.drop_column('users', 'email_expiry_alerts')
    op.drop_index('ix_alerts_type_level', 'alerts')
    op.drop_constraint('ck_alerts_level', 'alerts', type_='check')
    op.drop_constraint('uq_alerts_dedupe_key', 'alerts', type_='unique')
    for col in ('details', 'alert_level', 'location_id', 'dedupe_key'):
        op.drop_column('alerts', col)
