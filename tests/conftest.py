import secrets

import pytest

from carpeinkem.accounts import Accounts


@pytest.fixture(autouse=True)
def shared_address(monkeypatch):
    """Accounts from before each screen had its own key have one address for all of them. Most tests look through that."""
    insert = Accounts._insert
    monkeypatch.setattr(Accounts, "_insert", lambda self, db, name, hashed, owner=False, key=None:
                        insert(self, db, name, hashed, owner, key or secrets.token_urlsafe(24)))
