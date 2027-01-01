import secrets

import pytest

from carpeinkem import accounts
from carpeinkem.accounts import Accounts


@pytest.fixture(autouse=True)
def shared_address(monkeypatch):
    """Accounts from before each screen had its own key have one address for all of them. Most tests look through that."""
    insert = Accounts._insert
    monkeypatch.setattr(Accounts, "_insert", lambda self, db, name, hashed, owner=False, key=None:
                        insert(self, db, name, hashed, owner, key or secrets.token_urlsafe(24)))


@pytest.fixture(autouse=True)
def every_page(monkeypatch, request):
    """New people start in simple mode, which most tests aren't about. The ones marked `simple` are."""
    if not request.node.get_closest_marker("simple"):
        monkeypatch.setitem(accounts.NEW, "simple", False)


def pytest_configure(config):
    config.addinivalue_line("markers", "simple: new accounts start in simple mode, as they do on the site")
