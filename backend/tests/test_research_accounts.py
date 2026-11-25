import pytest

from invstr.models import Account
from invstr.services.research import resolve_account


@pytest.fixture
def s(s):
    session = s
    for n, k in (("Growth", "INVESTING"), ("Growth Two", "INVESTING"), ("Income", "INVESTING"),
                 ("Scalper", "DAY"), ("Replay x", "REPLAY")):
        session.add(Account(name=n, kind=k))
    session.flush()
    return session


def test_resolve_account(s):
    assert resolve_account(s, None) is None
    assert resolve_account(s, "  ") is None
    assert resolve_account(s, "7") == 7
    assert resolve_account(s, "growth") == resolve_account(s, "GROWTH")
    assert resolve_account(s, "inc") == resolve_account(s, "Income")
    with pytest.raises(ValueError, match='"Growth", "Growth Two", "Income"') as e:
        resolve_account(s, "gro two x")
    assert "Scalper" not in str(e.value)
    with pytest.raises(ValueError, match="matches several"):
        resolve_account(s, "row")
    with pytest.raises(ValueError, match="no investing account"):
        resolve_account(s, "scalper")
