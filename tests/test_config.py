import os

from backend.config import Settings


def test_port_falls_back_to_platform_port(monkeypatch):
    monkeypatch.delenv("DRIFTWATCH_PORT", raising=False)
    monkeypatch.setenv("PORT", "8080")
    assert Settings().port == 8080


def test_driftwatch_port_wins_over_platform_port(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_PORT", "9000")
    monkeypatch.setenv("PORT", "8080")
    assert Settings().port == 9000


def test_explicit_port_kwarg_wins(monkeypatch):
    monkeypatch.delenv("DRIFTWATCH_PORT", raising=False)
    monkeypatch.setenv("PORT", "8080")
    assert Settings(port=7000).port == 7000
