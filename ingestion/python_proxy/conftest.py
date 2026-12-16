import sqlite3

import pytest


@pytest.fixture
def home_db_factory():
    def factory(path):
        def connect():
            connection = sqlite3.connect(path, timeout=15)
            connection.row_factory = sqlite3.Row
            return connection

        return connect

    return factory
