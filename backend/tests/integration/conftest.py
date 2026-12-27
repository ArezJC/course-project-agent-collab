"""只允许集成测试访问启动器准备的回环测试库。"""
import os

import pytest

from app.core.config import Settings
from app.db.engine import database
from app.main import create_app


@pytest.fixture(scope="module")
def engine():
    assert os.environ.get("APP_ENV") == "test" and os.environ["DB_NAME"].endswith("_test")
    assert Settings.load().demo and os.environ["DB_HOST"] == "127.0.0.1"
    db = database()
    yield db
    db.dispose()


@pytest.fixture(scope="module")
def api(engine):
    return create_app()
