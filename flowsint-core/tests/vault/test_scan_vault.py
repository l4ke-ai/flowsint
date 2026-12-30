"""The vault of a scan keeps no connection between its requests."""

from sqlalchemy.orm import sessionmaker

from flowsint_core.core.models import Profile
from flowsint_core.core.vault import ScanVault, Vault


def test_every_request_has_a_session_of_its_own(db_session):
    users = [Profile(email=f"{n}@example.com", hashed_password="x") for n in "ab"]
    db_session.add_all(users)
    db_session.commit()
    owner, other = (user.id for user in users)
    Vault(db_session, owner).set_secret("API_KEY", "secret")
    opened = []

    def open_session():
        opened.append(sessionmaker(bind=db_session.get_bind())())
        return opened[-1]

    assert ScanVault(open_session, owner).get_secret("API_KEY") == "secret"
    assert ScanVault(open_session, other).get_secret("API_KEY") is None
    assert len(opened) == 2
    assert not any(session.in_transaction() for session in opened)
