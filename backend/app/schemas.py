from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, HttpUrl

Category = Literal["fake_urgency", "scarcity", "confirmshaming", "hidden_costs", "forced_action"]
Label = Literal[
    "fake_urgency", "scarcity", "confirmshaming", "hidden_costs", "forced_action", "none"
]
FeedbackKind = Literal["correct", "incorrect", "wrong_category", "missed"]
ClientId = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


class CandidateFeatures(BaseModel):
    ticking: bool = False
    resets_on_reload: bool = False
    is_decline: bool = False


class Candidate(BaseModel):
    ref: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=2000)
    tag: str = Field(default="", max_length=32)
    parent: str | None = Field(default=None, max_length=32)
    features: CandidateFeatures = CandidateFeatures()


class PageFeatures(BaseModel):
    is_checkout: bool = False
    has_password_field: bool = False
    has_guest_option: bool = False


class ScanIn(BaseModel):
    url: HttpUrl
    title: str = Field(default="", max_length=500)
    client_id: str = ClientId
    page: PageFeatures = PageFeatures()
    candidates: list[Candidate] = Field(max_length=3000)


class DetectionOut(BaseModel):
    id: int
    ref: str
    category: Category
    text: str
    confidence: float
    reasons: list[str]
    source: Literal["rules", "learned"]


class ScanOut(BaseModel):
    scan_id: int
    model_version: int
    host: str
    detections: list[DetectionOut]
    summary: dict[str, int]


class FeedbackIn(BaseModel):
    kind: FeedbackKind
    client_id: str = ClientId
    url: HttpUrl
    text: str = Field(min_length=3, max_length=300)
    detection_id: int | None = None
    scan_id: int | None = None
    suggested_category: Category | None = None
    comment: str | None = Field(default=None, max_length=500)


class FeedbackCreated(BaseModel):
    id: int
    status: Literal["pending"]


class ReviewIn(BaseModel):
    decision: Literal["approve", "reject"]
    label: Label | None = None
    note: str | None = Field(default=None, max_length=500)


class RebuildIn(BaseModel):
    notes: str | None = Field(default=None, max_length=500)
