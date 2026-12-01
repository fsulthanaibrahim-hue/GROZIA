"""Double-entry bookkeeping: chart of accounts, journal entries and their lines, and monthly accounting periods.

Every journal entry balances (total debit = total credit, checked before it is saved and again by a database trigger
when it is posted). Posted entries and their lines are never edited or deleted (a trigger refuses it): a mistake is
corrected with a reversal entry. Automatic entries carry the business record they come from (source_type / source_id)
and a unique source_key, so the same sale, refund or expense is never posted twice."""
from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, text

from app.db.base import Base
from app.models.common import _in, utcnow

ACCOUNT_TYPES = ("asset", "liability", "equity", "revenue", "expense")
JOURNAL_STATUSES = ("draft", "posted")


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"
    __table_args__ = (CheckConstraint(_in("account_type", ACCOUNT_TYPES), name="ck_ledger_accounts_type"),)
    id = Column(Integer, primary_key=True)
    code = Column(String(10), nullable=False, unique=True)
    name = Column(String(80), nullable=False)
    account_type = Column(String(10), nullable=False)
    parent_id = Column(Integer, ForeignKey("ledger_accounts.id"), nullable=True)
    is_group = Column(Boolean, nullable=False, default=False, server_default=text("false"))   # a heading: no postings
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    # the account automatic postings use for this purpose (cash, sales, gst_payable, exp_rent ...); NULL for others
    system_key = Column(String(40), nullable=True, unique=True)
    description = Column(String(300), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, server_default=text("now()"))


class AccountingPeriod(Base):
    """A calendar month. Closed periods accept no new entries (closing / reopening is Owner-only and audited)."""
    __tablename__ = "accounting_periods"
    __table_args__ = (CheckConstraint("status IN ('open', 'closed')", name="ck_accounting_periods_status"),)
    period = Column(String(7), primary_key=True)          # YYYY-MM
    status = Column(String(6), nullable=False, default="open")
    closed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    __table_args__ = (
        CheckConstraint(_in("status", JOURNAL_STATUSES), name="ck_journal_entries_status"),
        CheckConstraint("status <> 'posted' OR posted_at IS NOT NULL", name="ck_journal_entries_posted"),
        Index("ix_journal_entries_date", "entry_date"),
        Index("ix_journal_entries_source", "source_type", "source_id"),
    )
    id = Column(Integer, primary_key=True)
    entry_date = Column(Date, nullable=False)                 # shop business date (IST)
    period = Column(String(7), nullable=False, index=True)    # YYYY-MM of entry_date
    description = Column(String(300), nullable=False)
    source_type = Column(String(30), nullable=False)          # bill / refund / expense / cash_movement / stock_receipt / manual / reversal
    source_id = Column(Integer, nullable=True)
    source_key = Column(String(80), nullable=True, unique=True)   # one entry per business event (e.g. "bill:12:sale")
    status = Column(String(6), nullable=False, default="draft")
    reverses_id = Column(Integer, ForeignKey("journal_entries.id"), nullable=True, unique=True)   # this entry reverses that one
    reversed_by_id = Column(Integer, ForeignKey("journal_entries.id"), nullable=True)
    is_historical = Column(Boolean, nullable=False, default=False, server_default=text("false"))  # posted from an older record
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    posted_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    posted_at = Column(DateTime(timezone=True), nullable=True)


class JournalLine(Base):
    __tablename__ = "journal_lines"
    __table_args__ = (
        CheckConstraint("debit >= 0 AND credit >= 0 AND (debit = 0) <> (credit = 0)", name="ck_journal_lines_one_side"),
        Index("ix_journal_lines_account", "account_id"),
    )
    id = Column(Integer, primary_key=True)
    entry_id = Column(Integer, ForeignKey("journal_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = Column(Integer, ForeignKey("ledger_accounts.id"), nullable=False)
    debit = Column(Numeric(14, 2), nullable=False, default=0)
    credit = Column(Numeric(14, 2), nullable=False, default=0)
    description = Column(String(300), nullable=True)
