from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from smartmail.app import create_app
from smartmail.config import Settings
from smartmail.db import DB
from smartmail.deps import Actor
from smartmail.store import Store

H = {"X-SmartMail": "1"}
EMAIL, PASSWORD = "owner@example.com", "correct-horse-1"
ACTOR = Actor("Tester", "web")


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data=tmp_path / "data", ai=False, run_background=False)


@pytest.fixture
def app(settings: Settings, clock: Clock):
    return create_app(settings, clock=clock)


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def owner(client: TestClient) -> TestClient:
    r = client.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Owner"})
    assert r.status_code == 200, r.text
    return client


@pytest.fixture
def store(tmp_path: Path, clock: Clock) -> Store:
    return Store(DB(tmp_path / "s.sqlite"), tmp_path, clock=clock)


def make_key(owner: TestClient, name: str, scope: str = "send") -> tuple[str, dict]:
    r = owner.post("/api/v1/keys", json={"name": name, "scope": scope}, headers=H)
    assert r.status_code == 200, r.text
    d = r.json()
    return d["token"], d["key"]
