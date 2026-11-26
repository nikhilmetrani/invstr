import pytest
from sqlalchemy.orm import Session

from invstr.db import init_db, make_engine, make_session_factory


@pytest.fixture
def engine(tmp_path):
    eng = make_engine(str(tmp_path / "test.db"))
    init_db(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def s(engine):
    session: Session = make_session_factory(engine)()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture(autouse=True)
def _no_quote_network():
    """On-demand quotes never reach Yahoo in tests; a test that wants a fetcher sets its own."""
    from invstr.services import quotes

    def refuse(sym, day):
        raise RuntimeError("no network in tests")

    def refuse_extended(sym):
        raise RuntimeError("no network in tests")

    from invstr.services import stock_page

    stock_page.set_minute_fetcher(refuse)
    quotes.set_fetcher(refuse)
    quotes.set_extended_fetcher(refuse_extended)
    yield
    quotes.set_fetcher(None)
    stock_page.set_minute_fetcher(None)
    quotes.set_extended_fetcher(None)


@pytest.fixture(autouse=True)
def _no_outside_network():
    """Yahoo outside fetchers refuse in tests; a test that wants data calls set_fetchers."""
    from invstr.services import outside

    def refuse(sym):
        raise RuntimeError("no network in tests")

    outside.set_fetchers({p: refuse for p in outside.PARTS})
    outside._failed.clear()
    yield
    outside.wait_idle()
    outside.set_fetchers(None)
