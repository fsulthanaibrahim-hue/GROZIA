"""The shared date names (TODAY, YESTERDAY, LAST_MONTH) are refreshed before every test by conftest.current_dates, so a
run that crosses midnight (Asia/Kolkata) never compares a stale import-time date with the app's own today."""
from datetime import date, timedelta

from app.services import finance
import tests.conftest as conftest
import tests.test_consistency as consistency      # TODAY as an ISO string
import tests.test_ledger as ledger                 # TODAY and LAST_MONTH
import tests.test_accounts as accounts             # TODAY and YESTERDAY

STALE = date(2000, 1, 31)


def test_1_simulate_a_run_that_started_on_an_older_day():
    for mod in (conftest, ledger, accounts):
        mod.TODAY = STALE
    consistency.TODAY = STALE.isoformat()
    accounts.YESTERDAY = conftest.YESTERDAY = STALE - timedelta(days=1)
    ledger.LAST_MONTH = STALE


def test_2_the_next_test_sees_todays_dates_again():
    today = finance.today_ist()
    assert conftest.TODAY == ledger.TODAY == accounts.TODAY == today
    assert consistency.TODAY == today.isoformat()
    assert conftest.YESTERDAY == accounts.YESTERDAY == today - timedelta(days=1)
    assert ledger.LAST_MONTH == today.replace(day=1) - timedelta(days=1)
