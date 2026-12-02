from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

CLIENT = "test-client-0001"
OTHER_CLIENT = "test-client-0002"
URL = "https://shop.example/checkout"


def scan(client: TestClient, texts: list[str]) -> dict[str, Any]:
    response = client.post(
        "/api/scans",
        json={
            "url": URL,
            "title": "Example shop",
            "client_id": CLIENT,
            "page": {"is_checkout": True},
            "candidates": [{"ref": f"dp-{i}", "text": text} for i, text in enumerate(texts)],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def by_text(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {detection["text"]: detection for detection in result["detections"]}


def test_the_whole_feedback_loop_improves_the_model(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    page = [
        "Only 2 left in stock",
        "3 others have this in their cart",
        "No hidden fees at checkout.",
        "Add to cart",
    ]
    first = scan(client, page)
    assert first["model_version"] == 1
    found = by_text(first)
    assert "Only 2 left in stock" in found
    assert "3 others have this in their cart" not in found
    false_alarm = found["No hidden fees at checkout."]

    wrong = client.post(
        "/api/feedback",
        json={
            "kind": "incorrect",
            "client_id": CLIENT,
            "url": URL,
            "text": false_alarm["text"],
            "detection_id": false_alarm["id"],
        },
    )
    missed = client.post(
        "/api/feedback",
        json={
            "kind": "missed",
            "client_id": CLIENT,
            "url": URL,
            "text": "3 others have this in their cart",
            "scan_id": first["scan_id"],
            "suggested_category": "scarcity",
        },
    )
    assert wrong.status_code == 201 and missed.status_code == 201

    assert client.get("/api/feedback").status_code == 401
    pending = client.get("/api/feedback", headers=admin_headers).json()
    assert {row["proposed_label"] for row in pending} == {"none", "scarcity"}

    for row in pending:
        review = client.post(
            f"/api/feedback/{row['id']}/review",
            json={"decision": "approve"},
            headers=admin_headers,
        )
        assert review.status_code == 200
        assert review.json()["added_to_dataset"] is True

    models_before = client.get("/api/models").json()
    rebuilt = client.post("/api/models/rebuild", json={}, headers=admin_headers).json()
    assert rebuilt["version"] == 2
    assert rebuilt["train_size"] == 2
    assert rebuilt["metrics"]["f1"] > models_before[0]["metrics"]["f1"]

    second = scan(client, page)
    assert second["model_version"] == 2
    found_after = by_text(second)
    assert found_after["3 others have this in their cart"]["source"] == "learned"
    assert "No hidden fees at checkout." not in found_after

    rollback = client.post("/api/models/1/activate", headers=admin_headers)
    assert rollback.json()["version"] == 1
    assert scan(client, page)["model_version"] == 1


def test_feedback_is_validated(client: TestClient, admin_headers: dict[str, str]) -> None:
    result = scan(client, ["Only 2 left in stock"])
    detection = result["detections"][0]
    body = {
        "kind": "correct",
        "client_id": CLIENT,
        "url": URL,
        "text": detection["text"],
        "detection_id": detection["id"],
    }
    assert client.post("/api/feedback", json=body).status_code == 201
    assert client.post("/api/feedback", json=body).status_code == 409

    same_category = {**body, "kind": "wrong_category", "suggested_category": "scarcity"}
    assert client.post("/api/feedback", json=same_category).status_code == 422

    missed_without_category = {
        "kind": "missed",
        "client_id": OTHER_CLIENT,
        "url": URL,
        "text": "Hurry, almost sold out",
    }
    assert client.post("/api/feedback", json=missed_without_category).status_code == 422

    agreeing = client.post("/api/feedback", json={**body, "client_id": OTHER_CLIENT})
    assert agreeing.status_code == 201
    rows = client.get("/api/feedback", headers=admin_headers).json()
    assert all(row["agreeing_clients"] == 1 for row in rows)


def test_test_set_text_never_enters_training(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    created = client.post(
        "/api/feedback",
        json={
            "kind": "missed",
            "client_id": CLIENT,
            "url": URL,
            "text": "Hurry, 2 others have this in their cart too",
            "suggested_category": "scarcity",
        },
    ).json()
    review = client.post(
        f"/api/feedback/{created['id']}/review",
        json={"decision": "approve"},
        headers=admin_headers,
    ).json()
    assert review["added_to_dataset"] is False
    again = client.post(
        f"/api/feedback/{created['id']}/review",
        json={"decision": "reject"},
        headers=admin_headers,
    )
    assert again.status_code == 409


def test_nested_elements_are_reported_once(client: TestClient) -> None:
    response = client.post(
        "/api/scans",
        json={
            "url": URL,
            "client_id": CLIENT,
            "page": {"is_checkout": True},
            "candidates": [
                {"ref": "summary", "text": "Order summary Convenience fee ₹49 Total ₹2,067"},
                {"ref": "row", "parent": "summary", "text": "Convenience fee ₹49"},
                {"ref": "label", "parent": "row", "text": "Convenience fee"},
            ],
        },
    )
    assert response.status_code == 200
    assert [d["ref"] for d in response.json()["detections"]] == ["row"]


def test_scans_reject_bad_input(client: TestClient, admin_headers: dict[str, str]) -> None:
    bad_url = client.post(
        "/api/scans", json={"url": "not a url", "client_id": CLIENT, "candidates": []}
    )
    assert bad_url.status_code == 422
    bad_client = client.post("/api/scans", json={"url": URL, "client_id": "x", "candidates": []})
    assert bad_client.status_code == 422
    assert client.get("/api/scans").status_code == 401
    assert client.get("/api/scans", headers={"X-Admin-Token": "wrong"}).status_code == 401
    assert client.get("/api/scans", headers=admin_headers).status_code == 200
    assert client.get("/api/scans/999", headers=admin_headers).status_code == 404
    assert client.post("/api/models/99/activate", headers=admin_headers).status_code == 404
    assert (
        client.post(
            "/api/feedback/999/review", json={"decision": "approve"}, headers=admin_headers
        ).status_code
        == 404
    )


def test_every_copy_of_a_repeated_pattern_is_reported(client: TestClient) -> None:
    result = scan(client, ["Only few left", "Only few left", "Add to cart"])
    assert [d["ref"] for d in result["detections"]] == ["dp-0", "dp-1"]
    assert result["summary"]["scarcity"] == 2
