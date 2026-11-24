import pytest

from invstr.models import Account


@pytest.fixture(autouse=True)
def account_one(s):
    """A fresh database has no accounts; seed() normally creates account 1 (buying from every
    watchlist, as a new account does)."""
    s.add(Account(id=1, name="Paper account", watchlists_all=True))
    s.flush()
