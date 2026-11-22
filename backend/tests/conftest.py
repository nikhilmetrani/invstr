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
