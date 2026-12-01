"""double-entry ledger: chart of accounts, journal entries / lines, accounting periods

Adds the accounting layer on top of the existing records (bills, refunds, expenses, cash movements, goods received).
Nothing existing changes. The standard chart of accounts is created by the application on first use
(app.services.ledger.ensure_chart). Historical records are NOT posted by this migration: the Owner previews and posts
them (Accounts > Ledger > Post history), so no journal entry is created without a source record.

Database guards:
  * posted journal entries and their lines cannot be updated or deleted (only reversed_by_id may be set once);
  * an entry can only become 'posted' if its lines balance (debit = credit, at least two lines).

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-30 15:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0026'
down_revision: Union[str, Sequence[str], None] = '0025'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ledger_accounts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=10), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('account_type', sa.String(length=10), nullable=False),
        sa.Column('parent_id', sa.Integer(), nullable=True),
        sa.Column('is_group', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('system_key', sa.String(length=40), nullable=True),
        sa.Column('description', sa.String(length=300), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("account_type IN ('asset', 'liability', 'equity', 'revenue', 'expense')", name='ck_ledger_accounts_type'),
        sa.ForeignKeyConstraint(['parent_id'], ['ledger_accounts.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code'),
        sa.UniqueConstraint('system_key'),
    )
    op.create_table(
        'accounting_periods',
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('status', sa.String(length=6), nullable=False),
        sa.Column('closed_by', sa.Integer(), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('open', 'closed')", name='ck_accounting_periods_status'),
        sa.ForeignKeyConstraint(['closed_by'], ['users.id']),
        sa.PrimaryKeyConstraint('period'),
    )
    op.create_table(
        'journal_entries',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('entry_date', sa.Date(), nullable=False),
        sa.Column('period', sa.String(length=7), nullable=False),
        sa.Column('description', sa.String(length=300), nullable=False),
        sa.Column('source_type', sa.String(length=30), nullable=False),
        sa.Column('source_id', sa.Integer(), nullable=True),
        sa.Column('source_key', sa.String(length=80), nullable=True),
        sa.Column('status', sa.String(length=6), nullable=False),
        sa.Column('reverses_id', sa.Integer(), nullable=True),
        sa.Column('reversed_by_id', sa.Integer(), nullable=True),
        sa.Column('is_historical', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('posted_by', sa.Integer(), nullable=True),
        sa.Column('posted_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('draft', 'posted')", name='ck_journal_entries_status'),
        sa.CheckConstraint("status <> 'posted' OR posted_at IS NOT NULL", name='ck_journal_entries_posted'),
        sa.ForeignKeyConstraint(['reverses_id'], ['journal_entries.id']),
        sa.ForeignKeyConstraint(['reversed_by_id'], ['journal_entries.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['posted_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_key'),
        sa.UniqueConstraint('reverses_id'),
    )
    op.create_index('ix_journal_entries_date', 'journal_entries', ['entry_date'])
    op.create_index('ix_journal_entries_source', 'journal_entries', ['source_type', 'source_id'])
    op.create_index(op.f('ix_journal_entries_period'), 'journal_entries', ['period'])
    op.create_table(
        'journal_lines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('entry_id', sa.Integer(), nullable=False),
        sa.Column('account_id', sa.Integer(), nullable=False),
        sa.Column('debit', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('credit', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('description', sa.String(length=300), nullable=True),
        sa.CheckConstraint('debit >= 0 AND credit >= 0 AND (debit = 0) <> (credit = 0)', name='ck_journal_lines_one_side'),
        sa.ForeignKeyConstraint(['account_id'], ['ledger_accounts.id']),
        sa.ForeignKeyConstraint(['entry_id'], ['journal_entries.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_journal_lines_account', 'journal_lines', ['account_id'])
    op.create_index(op.f('ix_journal_lines_entry_id'), 'journal_lines', ['entry_id'])

    op.execute("""
CREATE FUNCTION journal_entry_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d numeric; c numeric; n int;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status = 'posted' THEN RAISE EXCEPTION 'posted journal entry % cannot be deleted: reverse it', OLD.id; END IF;
    RETURN OLD;
  END IF;
  IF OLD.status = 'posted' THEN
    -- the only change allowed to a posted entry: recording (once) which entry reverses it
    IF NEW.reversed_by_id IS DISTINCT FROM OLD.reversed_by_id AND OLD.reversed_by_id IS NULL
       AND (to_jsonb(NEW) - 'reversed_by_id') = (to_jsonb(OLD) - 'reversed_by_id') THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'posted journal entry % cannot be changed: reverse it', OLD.id;
  END IF;
  IF NEW.status = 'posted' THEN
    SELECT coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*) INTO d, c, n FROM journal_lines WHERE entry_id = NEW.id;
    IF n < 2 OR d <> c OR d = 0 THEN
      RAISE EXCEPTION 'journal entry % does not balance (debit %, credit %, % lines)', NEW.id, d, c, n;
    END IF;
  END IF;
  RETURN NEW;
END $$;
""")
    op.execute("CREATE TRIGGER trg_journal_entry_guard BEFORE UPDATE OR DELETE ON journal_entries "
               "FOR EACH ROW EXECUTE FUNCTION journal_entry_guard()")
    op.execute("""
CREATE FUNCTION journal_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s text;
BEGIN
  SELECT status INTO s FROM journal_entries WHERE id = (CASE WHEN TG_OP = 'INSERT' THEN NEW.entry_id ELSE OLD.entry_id END);
  IF s = 'posted' THEN RAISE EXCEPTION 'lines of a posted journal entry cannot be changed'; END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
""")
    op.execute("CREATE TRIGGER trg_journal_line_guard BEFORE INSERT OR UPDATE OR DELETE ON journal_lines "
               "FOR EACH ROW EXECUTE FUNCTION journal_line_guard()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_journal_line_guard ON journal_lines")
    op.execute("DROP TRIGGER IF EXISTS trg_journal_entry_guard ON journal_entries")
    op.execute("DROP FUNCTION IF EXISTS journal_line_guard()")
    op.execute("DROP FUNCTION IF EXISTS journal_entry_guard()")
    op.drop_index(op.f('ix_journal_lines_entry_id'), table_name='journal_lines')
    op.drop_index('ix_journal_lines_account', table_name='journal_lines')
    op.drop_table('journal_lines')
    op.drop_index(op.f('ix_journal_entries_period'), table_name='journal_entries')
    op.drop_index('ix_journal_entries_source', table_name='journal_entries')
    op.drop_index('ix_journal_entries_date', table_name='journal_entries')
    op.drop_table('journal_entries')
    op.drop_table('accounting_periods')
    op.drop_table('ledger_accounts')
