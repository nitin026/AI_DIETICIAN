"""
Phase 5.5: measurements are kept over time, coded with LOINC, exportable as
FHIR R4 Observations.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from fastapi.testclient import TestClient

from backend.main import app

PROFILE = {
    "age": 45, "gender": "male", "height_cm": 170, "weight_kg": 82, "waist_cm": 96,
    "activity_level": "sedentary", "goal": "lose_weight", "occupation": "Accountant",
}


def _signup(client: TestClient):
    resp = client.post("/api/auth/signup", json={
        "email": f"obs_{uuid.uuid4().hex[:10]}@example.com", "password": "TestPass123!",
        "name": "Obs User", "consents": {"core_service": True}})
    assert resp.status_code == 201, resp.text
    client.cookies.clear()
    data = resp.json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_profile_saves_record_weight_history_without_duplicates():
    client = TestClient(app)
    _, headers = _signup(client)
    for weight in (82, 82, 81.2):
        resp = client.put("/api/profile", headers=headers,
                          json={"health_profile": {**PROFILE, "weight_kg": weight}})
        assert resp.status_code == 200, resp.text
    series = client.get("/api/observations/series", headers=headers,
                        params={"keys": ["weight", "waist"]}).json()["series"]
    assert [p["value"] for p in series["weight"]] == [82.0, 81.2]
    assert [p["value"] for p in series["waist"]] == [96.0]


def test_confirmed_report_values_are_dated_to_the_test():
    client = TestClient(app)
    _, headers = _signup(client)
    test_day = (date.today() - timedelta(days=40)).isoformat()
    resp = client.post("/api/observations", headers=headers, json={
        "source": "report", "effective_date": test_day, "values": {"hba1c": 7.8, "fbs": 142, "ldl": None}})
    assert resp.status_code == 200, resp.text
    assert {o["key"] for o in resp.json()["stored"]} == {"hba1c", "fbs"}
    latest = client.get("/api/observations/latest", headers=headers).json()["latest"]
    assert latest["hba1c"]["code"] == "4548-4" and latest["hba1c"]["date"] == test_day


def test_implausible_unknown_or_future_values_are_refused():
    client = TestClient(app)
    _, headers = _signup(client)
    future = (date.today() + timedelta(days=3)).isoformat()
    for body in ({"values": {"hba1c": 78}},                      # misread 7.8
                 {"values": {"cortisol": 12}},                   # not a known measurement
                 {"values": {"weight": 70}, "effective_date": future}):
        assert client.post("/api/observations", headers=headers, json=body).status_code == 422, body
    # Nothing was half-written by the refused requests.
    assert client.get("/api/observations/latest", headers=headers).json()["latest"] == {}


def test_observations_are_private_and_exported_as_fhir():
    client = TestClient(app)
    owner_id, owner = _signup(client)
    _, other = _signup(client)
    client.post("/api/observations", headers=owner, json={"values": {"egfr": 52}})
    assert client.get("/api/observations/latest", headers=other).json()["latest"] == {}

    exported = client.get("/api/me/export", headers=owner).json()["observations"]
    assert exported == [{
        "resourceType": "Observation", "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": "62238-1", "display": "eGFR"}]},
        "subject": {"reference": f"Patient/{owner_id}"},
        "effectiveDateTime": exported[0]["effectiveDateTime"],
        "valueQuantity": {"value": 52.0, "unit": "mL/min/{1.73_m2}",
                          "system": "http://unitsofmeasure.org", "code": "mL/min/{1.73_m2}"},
    }]
