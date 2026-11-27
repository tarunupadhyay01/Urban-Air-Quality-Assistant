"""Unit tests for the Urban Air Quality Assistant (external APIs are mocked)."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as appmod  # noqa: E402


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def fake_get_factory(aqi, found=True):
    def fake_get(url, **kwargs):
        if "geocoding" in url:
            if not found:
                return FakeResponse({})
            return FakeResponse({"results": [{
                "name": "Meerut", "admin1": "Uttar Pradesh", "country": "India",
                "latitude": 28.98, "longitude": 77.7}]})
        return FakeResponse({"current": {
            "us_aqi": aqi, "pm2_5": 12.5, "pm10": 30.1, "nitrogen_dioxide": 8.0,
            "ozone": 40.2, "carbon_monoxide": 210.0, "time": "2026-11-27T10:00"}})
    return fake_get


@pytest.fixture
def client():
    appmod.app.config["TESTING"] = True
    return appmod.app.test_client()


# ---------- clean_city ----------
def test_clean_city_accepts_normal_names():
    assert appmod.clean_city("  Meerut ") == "Meerut"
    assert appmod.clean_city("St. John's, Canada") == "St. John's, Canada"


@pytest.mark.parametrize("bad", ["", "   ", None, "a" * 81, "<script>", "Delhi;DROP"])
def test_clean_city_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        appmod.clean_city(bad)


# ---------- AQI categories ----------
@pytest.mark.parametrize("aqi,category", [
    (25, "Good"), (50, "Good"), (51, "Moderate"), (100, "Moderate"),
    (125, "Unhealthy for sensitive groups"), (175, "Unhealthy"),
    (250, "Very unhealthy"), (350, "Hazardous"),
])
def test_aqi_category_boundaries(monkeypatch, aqi, category):
    monkeypatch.setattr(appmod.HTTP, "get", fake_get_factory(aqi))
    result = appmod.get_air_quality("Meerut")
    assert result["category"] == category
    assert result["aqi"] == aqi
    assert set(result["pollutants"]) == {"PM2.5", "PM10", "NO₂", "Ozone", "CO"}


def test_city_not_found_raises_lookup_error(monkeypatch):
    monkeypatch.setattr(appmod.HTTP, "get", fake_get_factory(10, found=False))
    with pytest.raises(LookupError):
        appmod.get_air_quality("Nowhereville")


# ---------- HTTP endpoints ----------
def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200 and res.get_json() == {"status": "ok"}


def test_home_page_renders(client):
    assert client.get("/").status_code == 200


def test_aqi_endpoint_success(client, monkeypatch):
    monkeypatch.setattr(appmod.HTTP, "get", fake_get_factory(80))
    res = client.get("/api/aqi?city=Meerut")
    data = res.get_json()
    assert res.status_code == 200
    assert data["city"] == "Meerut" and data["category"] == "Moderate"


def test_aqi_endpoint_invalid_city_returns_400(client):
    assert client.get("/api/aqi?city=%3Cbad%3E").status_code == 400


def test_aqi_endpoint_unknown_city_returns_404(client, monkeypatch):
    monkeypatch.setattr(appmod.HTTP, "get", fake_get_factory(10, found=False))
    assert client.get("/api/aqi?city=Zzzz").status_code == 404


def test_aqi_endpoint_provider_failure_returns_502(client, monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(appmod.HTTP, "get", boom)
    assert client.get("/api/aqi?city=Meerut").status_code == 502


def test_assistant_requires_question(client):
    assert client.post("/api/assistant", json={"question": " "}).status_code == 400


def test_assistant_rejects_too_long_question(client):
    assert client.post("/api/assistant", json={"question": "x" * 1201}).status_code == 400


def test_assistant_without_api_key_returns_503(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert client.post("/api/assistant", json={"question": "Is it safe to jog?"}).status_code == 503


def test_assistant_success_with_mocked_gemini(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    fake_client = SimpleNamespace(models=SimpleNamespace(
        generate_content=lambda model, contents: SimpleNamespace(text="Wear a mask outdoors.")))
    monkeypatch.setattr(appmod.genai, "Client", lambda api_key: fake_client)
    res = client.post("/api/assistant", json={
        "question": "Is it safe to jog?",
        "aqi": {"city": "Meerut", "aqi": 160, "category": "Unhealthy", "pollutants": {}}})
    assert res.status_code == 200 and res.get_json()["answer"] == "Wear a mask outdoors."


def test_assistant_gemini_failure_returns_502(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    def boom(api_key):
        raise RuntimeError("quota")
    monkeypatch.setattr(appmod.genai, "Client", boom)
    assert client.post("/api/assistant", json={"question": "hi"}).status_code == 502
