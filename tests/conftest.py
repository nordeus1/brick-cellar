import pytest


@pytest.fixture(autouse=True)
def no_network_fx(monkeypatch):
    """Never hit api.nbp.pl from tests; fx tests patch fx._fetch themselves."""
    from app import fx

    def offline():
        raise OSError("offline in tests")
    monkeypatch.setattr(fx, "_fetch", offline)
    fx._cache.update(rates=None, at=0.0, display=None, display_at=0.0)
