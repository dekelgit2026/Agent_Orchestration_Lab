"""Tests never read real web pages: the live Zap price check is off here (it has its own offline tests in ShopIQ)."""
import pytest


@pytest.fixture(autouse=True)
def no_live_prices(monkeypatch):
    monkeypatch.setenv("SHOPIQ_LIVE_PRICES", "0")
