"""
Phase 3.5: food photos never produce invented numbers.
"""
from __future__ import annotations

import asyncio
import io
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
from backend.services import chat_image_service
from backend.services.chat_image_service import analyze_chat_upload, nutrition_from_items, strip_and_shrink


def _jpeg_with_gps() -> bytes:
    image = Image.new("RGB", (40, 30), (200, 120, 40))
    exif = Image.Exif()
    exif[0x8825] = {2: (28.0, 36.0, 0.0)}   # GPSInfo: latitude
    exif[0x010F] = "PhoneMaker"             # Make
    out = io.BytesIO()
    image.save(out, format="JPEG", exif=exif)
    return out.getvalue()


def test_no_vision_key_means_no_numbers(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    result = asyncio.run(analyze_chat_upload(_jpeg_with_gps(), "IMG_1234.jpg", "image/jpeg"))
    assert result["recognised"] is False
    assert result["analysis"] is None
    assert "Thali" not in json.dumps(result)


def test_metadata_is_stripped_before_upload():
    cleaned, mime = strip_and_shrink(_jpeg_with_gps(), "image/jpeg")
    with Image.open(io.BytesIO(cleaned)) as image:
        assert not image.getexif()
    assert mime == "image/jpeg"


def test_large_images_are_downscaled():
    big = io.BytesIO()
    Image.new("RGB", (4000, 3000)).save(big, format="JPEG")
    cleaned, _ = strip_and_shrink(big.getvalue(), "image/jpeg")
    with Image.open(io.BytesIO(cleaned)) as image:
        assert max(image.size) <= chat_image_service.MAX_IMAGE_SIDE


def _fake_gemini(monkeypatch, body: dict):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class FakeClient:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, json=None):
            return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(chat_image_service.httpx, "AsyncClient", FakeClient)


def test_nutrition_comes_from_ifct_not_from_the_model(monkeypatch):
    items = {"items": [
        {"name": "phulka", "main_ingredient": "atta", "cooked_grams": 76, "household_measure": "2 phulkas",
         "confidence": 0.8, "calories": 9999},
        {"name": "toor dal", "main_ingredient": "toor dal", "cooked_grams": 150, "confidence": 0.7},
    ], "dish_name": "Phulka with dal"}
    _fake_gemini(monkeypatch, {"candidates": [{"content": {"parts": [{"text": json.dumps(items)}]}}]})
    result = asyncio.run(analyze_chat_upload(_jpeg_with_gps(), "meal.jpg", "image/jpeg"))
    assert result["recognised"] is True
    # 2 phulkas ~ 61 g atta (A019 ~320 kcal/100 g) + 150 g cooked dal ~ 30 g dry (B021 ~331)
    assert 250 < result["nutrition"]["calories"] < 400
    assert result["confidence_score"] == 0.7
    assert all("IFCT 2017" in item["source"] for item in result["items"])


def test_a_safety_blocked_response_is_not_a_crash(monkeypatch):
    _fake_gemini(monkeypatch, {"promptFeedback": {"blockReason": "SAFETY"}})
    result = asyncio.run(analyze_chat_upload(_jpeg_with_gps(), "meal.jpg", "image/jpeg"))
    assert result["recognised"] is False


def test_unmatched_items_are_listed_not_guessed():
    computed = nutrition_from_items([{"name": "unobtainium curry", "cooked_grams": 200}])
    assert computed["items"] == [] and computed["totals"] is None
    assert computed["unresolved"] == ["unobtainium curry"]


def test_confirmed_log_recomputes_on_the_server(auth_user):
    client = TestClient(app)
    user_id, headers = auth_user(client)
    resp = client.post("/api/chat-image/log-confirmed", headers=headers, json={
        "user_id": user_id, "dish_name": "Curd rice", "meal_type": "lunch",
        "items": [{"name": "rice", "cooked_grams": 300}, {"name": "curd", "cooked_grams": 100}],
    })
    assert resp.status_code == 200
    logged = resp.json()["item"]
    # 300 g cooked rice ~ 100 g raw (~356 kcal) + 100 g curd (~73 kcal)
    assert 380 < logged["calories"] < 470


def test_log_meal_without_a_date_no_longer_500s(auth_user):
    client = TestClient(app)
    user_id, headers = auth_user(client)
    resp = client.post("/api/chat-image/log-meal", headers=headers, json={
        "user_id": user_id, "meal_name": "Poha", "calories": 300, "protein_g": 6,
        "carbs_g": 50, "fat_g": 8})
    assert resp.status_code == 200 and resp.json()["item"]["date"]


def test_non_image_bytes_are_refused(auth_user):
    client = TestClient(app)
    _, headers = auth_user(client)
    resp = client.post("/api/chat-image", headers=headers,
                       files={"file": ("meal.jpg", b"%PDF-1.4 not an image", "image/jpeg")})
    assert resp.status_code == 415


def test_oversized_upload_is_refused(auth_user, monkeypatch):
    from backend.routers import chat_image_router
    monkeypatch.setattr(chat_image_router, "MAX_UPLOAD_BYTES", 1000)
    client = TestClient(app)
    _, headers = auth_user(client)
    resp = client.post("/api/chat-image", headers=headers,
                       files={"file": ("meal.jpg", b"\xff\xd8\xff" + b"0" * 5000, "image/jpeg")})
    assert resp.status_code == 413
