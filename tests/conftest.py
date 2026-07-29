import os
import tempfile

os.environ.setdefault("SYNC_TOOL_DATA_DIR", tempfile.mkdtemp(prefix="sync_tool_test_"))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sync_tool.storage.models import Base


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()
