import pytest


@pytest.fixture(autouse=True)
def no_network_fx(monkeypatch):
    """Never hit api.nbp.pl from tests; fx tests patch fx._fetch themselves.
    Tests share one database, so rates and the display currency are reset after each test."""
    from app import fx

    def offline():
        raise OSError("offline in tests")
    monkeypatch.setattr(fx, "_fetch", offline)
    fx._cache.update(rates=None, at=0.0, display=None, display_at=0.0)
    from app import secrets_store
    secrets_store.reset_cache()
    yield
    secrets_store.reset_cache()
    from app.db import SessionLocal
    from app.models import Meta
    try:
        with SessionLocal() as db:
            db.query(Meta).filter(Meta.key.in_(["nbp_rates", "display_currency"])).delete(synchronize_session=False)
            db.commit()
    except Exception:  # noqa: BLE001  (tables may not exist if the test never started the app)
        pass
    fx._cache.update(rates=None, at=0.0, display=None, display_at=0.0)
