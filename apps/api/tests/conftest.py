import pytest


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    yield
    get_settings.cache_clear()
    reset_db_state()