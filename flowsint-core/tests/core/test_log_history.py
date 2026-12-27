"""What was shown live is in the history once, also after a database failure."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from flowsint_core.core import logger as logger_module
from flowsint_core.core.logger import LoggerSingleton
from flowsint_core.core.models import Log
from tests import factories


class Database:
    """Sessions of the test database that fail when told to."""

    def __init__(self, engine):
        self.down = False
        self.lose_answer = False
        database = self

        class Failing(Session):
            def commit(self):
                if database.down:
                    raise OperationalError("COMMIT", {}, Exception("no connection"))
                super().commit()
                if database.lose_answer:
                    database.lose_answer = False
                    raise OperationalError("COMMIT", {}, Exception("no answer"))

        self.sessions = sessionmaker(bind=engine, class_=Failing)


@pytest.fixture
def database(db_session, monkeypatch):
    database = Database(db_session.get_bind())
    monkeypatch.setattr(logger_module, "SessionLocal", database.sessions)
    return database


@pytest.fixture
def events(monkeypatch):
    shown = []
    monkeypatch.setattr(
        logger_module.emit_event_task,
        "apply",
        lambda args: shown.append((args[0], args[3]["message"])),
    )
    return shown


@pytest.fixture
def logger(database, events, monkeypatch):
    monkeypatch.setattr(LoggerSingleton, "_instance", None)
    return LoggerSingleton(auto_start=False)


@pytest.fixture
def sketch(db_session):
    for name in ("Profile", "Investigation", "Sketch"):
        getattr(factories, f"{name}Factory")._meta.sqlalchemy_session = db_session
    return factories.SketchFactory().id


def saved(db_session):
    db_session.expire_all()
    logs = db_session.query(Log).order_by(Log.created_at)
    return [(str(log.id), log.content["message"]) for log in logs]


def test_history_has_the_ids_of_the_live_messages(logger, sketch, db_session, events):
    logger.info(sketch, {"message": "one"})
    logger.error(sketch, {"message": "two"})
    logger.flush()

    assert saved(db_session) == events and len(events) == 2


def test_messages_wait_for_the_database(logger, sketch, db_session, events, database):
    database.down = True
    logger.info(sketch, {"message": "one"})
    logger.flush()
    logger.info(sketch, {"message": "two"})
    logger.flush()
    assert saved(db_session) == []

    database.down = False
    logger.flush()

    assert saved(db_session) == events and len(events) == 2


def test_lost_answer_makes_no_duplicates(logger, sketch, db_session, events, database):
    database.lose_answer = True
    logger.info(sketch, {"message": "one"})
    logger.flush()
    logger.info(sketch, {"message": "two"})
    logger.flush()

    assert saved(db_session) == events and len(events) == 2


@pytest.mark.parametrize("refused", [str(uuid4()), "system"])
def test_refused_message_does_not_take_the_others(
    logger, sketch, db_session, refused, caplog
):
    logger.info(sketch, {"message": "one"})
    logger.info(refused, {"message": "of no sketch"})
    logger.info(sketch, {"message": "two"})
    logger.flush()
    logger.flush()

    assert [message for _, message in saved(db_session)] == ["one", "two"]
    assert "Failed to insert a log" in caplog.text
    assert "of no sketch" not in caplog.text


def test_the_oldest_are_dropped_at_the_limit(
    logger, sketch, db_session, database, monkeypatch
):
    monkeypatch.setattr(logger_module, "MAX_UNSAVED", 2)
    database.down = True
    for text in ("one", "two", "three"):
        logger.info(sketch, {"message": text})
    logger.flush()
    database.down = False
    logger.flush()

    assert [message for _, message in saved(db_session)] == ["two", "three"]
