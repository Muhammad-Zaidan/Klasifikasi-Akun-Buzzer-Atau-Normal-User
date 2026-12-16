import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from buzzer_detector.config import Settings  # noqa: E402


def make_settings(**kw) -> Settings:
    base = dict(x_bearer_token="", youtube_api_key="", ig_access_token="", ig_user_id="", threads_access_token="",
                scrapecreators_api_key="", x_coordination_check=False)
    base.update(kw)
    return Settings(**base)


class Router:
    """httpx.MockTransport sederhana: cocokkan (host, path) -> handler/respons."""

    def __init__(self):
        self.routes = []
        self.calls = []

    def add(self, host, path, response=None, status=200, handler=None):
        self.routes.append((host, path, response, status, handler))
        return self

    def __call__(self, request: httpx.Request):
        self.calls.append(request)
        for host, path, response, status, handler in self.routes:
            if request.url.host == host and (request.url.path == path or (path.endswith("*") and request.url.path.startswith(path[:-1]))):
                if handler:
                    return handler(request)
                return httpx.Response(status, json=response)
        return httpx.Response(599, json={"error": f"no route for {request.url}"})

    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


@pytest.fixture
def router():
    return Router()


@pytest.fixture(scope="session")
def bundle():
    from buzzer_detector.modeling import load_bundle

    return load_bundle(ROOT / "model.joblib")


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch):
    """Coba-ulang tetap diuji, tetapi tanpa menunggu."""
    from buzzer_detector.sources import base

    monkeypatch.setattr(base, "RETRY_BASE_DELAY", 0.0)
