from __future__ import annotations

from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, HTTPException, Query, status

from ..deps import Admin, Conn, host_of
from ..detector import NONE_LABEL, normalize
from ..schemas import FeedbackCreated, FeedbackIn, ReviewIn

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


def proposed_label(row: dict[str, Any]) -> str:
    if row["kind"] == "incorrect":
        return NONE_LABEL
    if row["kind"] == "correct":
        return str(row["detected_category"])
    return str(row["suggested_category"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=FeedbackCreated)
def submit_feedback(body: FeedbackIn, conn: Conn) -> FeedbackCreated:
    text = body.text.strip()
    detected_category: str | None = None
    scan_id = body.scan_id
    model_version: int | None = None

    if body.kind == "missed":
        if body.suggested_category is None:
            raise HTTPException(422, "Choose the category of the missed dark pattern")
    else:
        if body.detection_id is None:
            raise HTTPException(422, "Feedback on a detection needs its detection_id")
        detection = conn.execute(
            """
            select d.text, d.category, d.scan_id, s.model_version
            from detections d join scans s on s.id = d.scan_id where d.id = %s
            """,
            (body.detection_id,),
        ).fetchone()
        if detection is None:
            raise HTTPException(404, "Detection not found")
        text = detection["text"]
        detected_category = detection["category"]
        scan_id = detection["scan_id"]
        model_version = detection["model_version"]
        if body.kind == "wrong_category" and body.suggested_category in (None, detected_category):
            raise HTTPException(422, "Choose a category different from the detected one")

    if scan_id is not None and model_version is None:
        scan = conn.execute("select model_version from scans where id = %s", (scan_id,)).fetchone()
        model_version = scan["model_version"] if scan else None

    try:
        row = conn.execute(
            """
            insert into feedback (kind, detection_id, scan_id, detected_category,
                                  suggested_category, text, normalized, url, host, client_id,
                                  comment, model_version)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id
            """,
            (
                body.kind,
                body.detection_id,
                scan_id,
                detected_category,
                body.suggested_category if body.kind in ("wrong_category", "missed") else None,
                text,
                normalize(text),
                str(body.url),
                host_of(body.url),
                body.client_id,
                body.comment,
                model_version,
            ),
        ).fetchone()
    except psycopg.errors.UniqueViolation as error:
        if error.diag.constraint_name == "feedback_once_per_client":
            raise HTTPException(409, "You already sent this feedback") from error
        raise
    if row is None:
        raise HTTPException(500, "Feedback was not saved")
    return FeedbackCreated(id=row["id"], status="pending")


@router.get("")
def list_feedback(
    conn: Conn,
    _: Admin,
    status_filter: Annotated[str | None, Query(alias="status")] = "pending",
    limit: Annotated[int, Query(le=500)] = 100,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        select f.*,
          (select count(distinct o.client_id) from feedback o
            where o.normalized = f.normalized and o.kind = f.kind
              and o.id <> f.id and o.client_id <> f.client_id) as agreeing_clients,
          (select count(*) from feedback o
            where o.normalized = f.normalized and o.kind <> f.kind) as conflicting_reports,
          exists (select 1 from dataset_items t
            where t.split = 'test' and t.normalized = f.normalized) as in_test_set
        from feedback f
        where %(status)s::text is null or f.status = %(status)s
        order by f.created_at desc limit %(limit)s
        """,
        {"status": status_filter or None, "limit": limit},
    ).fetchall()
    for row in rows:
        row["proposed_label"] = proposed_label(row)
    return rows


@router.post("/{feedback_id}/review")
def review_feedback(feedback_id: int, body: ReviewIn, conn: Conn, _: Admin) -> dict[str, Any]:
    row = conn.execute("select * from feedback where id = %s for update", (feedback_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Feedback not found")
    if row["status"] != "pending":
        raise HTTPException(409, f"Feedback was already {row['status']}")

    if body.decision == "reject":
        conn.execute(
            """
            update feedback set status = 'rejected', reviewer_note = %s, reviewed_at = now()
            where id = %s
            """,
            (body.note, feedback_id),
        )
        return {"id": feedback_id, "status": "rejected", "added_to_dataset": False}

    label = body.label or proposed_label(row)
    conn.execute(
        """
        update feedback set status = 'approved', final_label = %s, reviewer_note = %s,
                            reviewed_at = now()
        where id = %s
        """,
        (label, body.note, feedback_id),
    )
    in_test = conn.execute(
        "select 1 from dataset_items where split = 'test' and normalized = %s",
        (row["normalized"],),
    ).fetchone()
    if in_test is not None:
        return {
            "id": feedback_id,
            "status": "approved",
            "label": label,
            "added_to_dataset": False,
            "reason": "The same text is in the test set, so it stays out of training",
        }
    added = conn.execute(
        """
        insert into dataset_items (text, normalized, label, split, source, feedback_id)
        values (%s, %s, %s, 'train', 'feedback', %s)
        on conflict (split, normalized, label) do nothing returning id
        """,
        (row["text"], row["normalized"], label, feedback_id),
    ).fetchone()
    return {
        "id": feedback_id,
        "status": "approved",
        "label": label,
        "added_to_dataset": added is not None,
        "dataset_item_id": added["id"] if added else None,
    }
