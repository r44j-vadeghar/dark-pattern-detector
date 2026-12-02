from __future__ import annotations

from collections import Counter
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from psycopg.types.json import Jsonb

from .. import db
from ..deps import Admin, Conn, host_of
from ..detector import CATEGORIES, Detection, detect, keep_innermost_strongest
from ..schemas import DetectionOut, ScanIn, ScanOut

router = APIRouter(prefix="/api", tags=["scans"])


@router.post("/scans", response_model=ScanOut)
def create_scan(body: ScanIn, conn: Conn) -> ScanOut:
    version, examples = db.active_examples(conn)
    host = host_of(body.url)
    page = body.page.model_dump()
    hits: dict[str, tuple[str, Detection]] = {}
    for candidate in body.candidates:
        hit = detect(candidate.text, candidate.features.model_dump(), page, examples)
        if hit is not None:
            hits[candidate.ref] = (candidate.text.strip(), hit)
    parents = {candidate.ref: candidate.parent for candidate in body.candidates}
    kept = keep_innermost_strongest(
        {ref: hit for ref, (_, hit) in hits.items()},
        parents,
    )

    scan = conn.execute(
        """
        insert into scans (url, host, title, client_id, model_version, candidate_count)
        values (%s, %s, %s, %s, %s, %s) returning id
        """,
        (str(body.url), host, body.title, body.client_id, version, len(body.candidates)),
    ).fetchone()
    if scan is None:
        raise HTTPException(500, "Scan was not saved")

    detections: list[DetectionOut] = []
    for candidate in body.candidates:
        if candidate.ref not in kept:
            continue
        text, hit = hits[candidate.ref]
        row = conn.execute(
            """
            insert into detections (scan_id, ref, category, text, confidence, reasons, source)
            values (%s, %s, %s, %s, %s, %s, %s) returning id
            """,
            (
                scan["id"],
                candidate.ref,
                hit.category,
                text,
                hit.confidence,
                Jsonb(list(hit.reasons)),
                hit.source,
            ),
        ).fetchone()
        if row is None:
            raise HTTPException(500, "Detection was not saved")
        detections.append(
            DetectionOut.model_validate(
                {
                    "id": row["id"],
                    "ref": candidate.ref,
                    "category": hit.category,
                    "text": text,
                    "confidence": hit.confidence,
                    "reasons": list(hit.reasons),
                    "source": hit.source,
                }
            )
        )

    counts: Counter[str] = Counter(detection.category for detection in detections)
    return ScanOut(
        scan_id=scan["id"],
        model_version=version,
        host=host,
        detections=detections,
        summary={category: counts.get(category, 0) for category in CATEGORIES},
    )


@router.get("/scans")
def list_scans(
    conn: Conn, _: Admin, host: str | None = None, limit: Annotated[int, Query(le=200)] = 50
) -> list[dict[str, Any]]:
    return conn.execute(
        """
        select s.id, s.url, s.host, s.title, s.model_version, s.candidate_count, s.created_at,
               count(d.id) as detection_count
        from scans s left join detections d on d.scan_id = s.id
        where %(host)s::text is null or s.host = %(host)s
        group by s.id order by s.created_at desc limit %(limit)s
        """,
        {"host": host, "limit": limit},
    ).fetchall()


@router.get("/scans/{scan_id}")
def get_scan(scan_id: int, conn: Conn, _: Admin) -> dict[str, Any]:
    scan = conn.execute("select * from scans where id = %s", (scan_id,)).fetchone()
    if scan is None:
        raise HTTPException(404, "Scan not found")
    scan["detections"] = conn.execute(
        "select * from detections where scan_id = %s order by id", (scan_id,)
    ).fetchall()
    return scan


@router.get("/sites/{host}/summary")
def site_summary(host: str, conn: Conn) -> dict[str, Any]:
    host = host.lower()
    totals = conn.execute(
        """
        select count(*) as scans, min(created_at) as first_scanned, max(created_at) as last_scanned
        from scans where host = %s
        """,
        (host,),
    ).fetchone()
    latest = conn.execute(
        "select id from scans where host = %s order by created_at desc limit 1", (host,)
    ).fetchone()
    by_category = {category: 0 for category in CATEGORIES}
    if latest is not None:
        for row in conn.execute(
            "select category, count(*) as n from detections where scan_id = %s group by category",
            (latest["id"],),
        ).fetchall():
            by_category[row["category"]] = row["n"]
    reports = conn.execute("select count(*) as n from feedback where host = %s", (host,)).fetchone()
    return {
        "host": host,
        **(totals or {}),
        "latest_scan_id": latest["id"] if latest else None,
        "latest_by_category": by_category,
        "feedback_count": reports["n"] if reports else 0,
    }
