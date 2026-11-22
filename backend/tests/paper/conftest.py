import pytest

from invstr.models import Account


@pytest.fixture(autouse=True)
def account_one(s):
    """A fresh database has no accounts; seed() normally creates account 1."""
    s.add(Account(id=1, name="Paper account"))
    s.flush()
