"""过火评估归属定位与接手补报专用路由。

前缀 ``/api/burn-attribution``。身份通过 ``X-Actor-Id`` / ``X-Actor-Role``
请求头或请求体 ``actor`` 传递（验收脚本与前端专席都按此约定）。
路由只做参数装配与 HTTP 状态映射，业务规则全部在
``app.burn_attribution.service``。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.burn_attribution.service import burn_service

router = APIRouter(prefix="/api/burn-attribution", tags=["过火归属补报"])


class ActorIn(BaseModel):
    id: str
    role: str | None = None
    name: str | None = None


class OpenPendingIn(BaseModel):
    actor: ActorIn | None = None
    preferred_fire_uid: str | None = None


class SignOffIn(BaseModel):
    actor: ActorIn | None = None
    fire_uid: str
    draft_id: str
    corrected_location: str | None = None
    note: str | None = None
    expected_revision: int | None = None


class ReceiptIn(BaseModel):
    actor: ActorIn | None = None


class ReopenIn(BaseModel):
    actor: ActorIn | None = None
    receipt_no: str | None = None
    note: str | None = None


class AdvanceIn(BaseModel):
    actor: ActorIn | None = None
    step: str = "continue"
    session_token: str | None = None
    note: str | None = None


class FireSupplementIn(BaseModel):
    actor: ActorIn | None = None
    note: str | None = None


class PhotoIn(BaseModel):
    actor: ActorIn | None = None
    photo_id: str
    seq: int = 0
    filename: str = ""
    sha256: str
    idempotency_key: str | None = None
    size: int | None = None


class DisconnectIn(BaseModel):
    actor: ActorIn | None = None


class ClaimIn(BaseModel):
    actor: ActorIn | None = None
    fire_uid: str
    photo_ids: list[str] | None = None
    receipt_no: str | None = None
    note: str | None = None


class AdoptIn(BaseModel):
    actor: ActorIn | None = None
    photo_ids: list[str] | None = None
    session_token: str | None = None


class OriginCheckIn(BaseModel):
    actor: ActorIn | None = None
    result: str
    note: str | None = None


def _actor(request: Request, body_actor: ActorIn | None) -> dict[str, Any] | None:
    if body_actor is not None and body_actor.id:
        return {"id": body_actor.id, "role": body_actor.role or "UNKNOWN", "name": body_actor.name}
    actor_id = request.headers.get("x-actor-id")
    if actor_id:
        return {
            "id": actor_id,
            "role": request.headers.get("x-actor-role", "UNKNOWN"),
            "name": request.headers.get("x-actor-name"),
        }
    return None


# ------------------------------------------------------------------ 只读视图
@router.get("/actors")
def list_actors() -> dict[str, Any]:
    return {"items": burn_service.actors()}


@router.get("/state")
def full_state() -> dict[str, Any]:
    return burn_service.overview()


@router.post("/reset")
def reset_scenario() -> dict[str, Any]:
    return burn_service.reset()


@router.get("/fire-sources")
def list_fire_sources(year: int | None = None, code: str | None = None) -> dict[str, Any]:
    return {"items": burn_service.list_fire_sources(year=year, code=code)}


@router.get("/fire-sources/{fire_uid}")
def get_fire_source(fire_uid: str) -> dict[str, Any]:
    return burn_service.get_fire_source(fire_uid)


@router.get("/fire-sources/{fire_uid}/assessments")
def assessments_by_source(fire_uid: str) -> dict[str, Any]:
    """按真实火情来源定位评估：另一年同简称记录不会带入。"""
    return {"items": burn_service.assessments_by_source(fire_uid)}


@router.post("/fire-sources/{fire_uid}/supplements")
def create_fire_supplement(fire_uid: str, payload: FireSupplementIn, request: Request) -> dict[str, Any]:
    return burn_service.create_fire_supplement(
        fire_uid, _actor(request, payload.actor), payload.note
    )


@router.get("/assessments")
def list_assessments(fire_uid: str | None = None, mode: str | None = None) -> dict[str, Any]:
    return {"items": burn_service.list_assessments(fire_uid=fire_uid, mode=mode)}


@router.get("/assessments/{assessment_id}")
def get_assessment(assessment_id: str) -> dict[str, Any]:
    return burn_service.get_assessment(assessment_id)


@router.get("/assessments/{assessment_id}/origin-text")
def origin_text(assessment_id: str) -> dict[str, Any]:
    return burn_service.origin_text(assessment_id)


@router.post("/assessments/{assessment_id}/origin-check")
def origin_check(assessment_id: str, payload: OriginCheckIn, request: Request) -> dict[str, Any]:
    return burn_service.record_origin_check(
        assessment_id, _actor(request, payload.actor), payload.result, payload.note
    )


@router.post("/assessments/{assessment_id}/handover-receipts")
def issue_handover_receipt(assessment_id: str, payload: ReceiptIn, request: Request) -> dict[str, Any]:
    return burn_service.issue_handover_receipt(assessment_id, _actor(request, payload.actor))


@router.get("/candidates")
def resolve_candidates(name: str | None = None, code: str | None = None, region: str | None = None) -> dict[str, Any]:
    return burn_service.resolve_candidates(name=name, code=code, region=region)


@router.get("/candidates/{candidate_id}")
def candidate_detail(candidate_id: str) -> dict[str, Any]:
    return burn_service.candidate_detail(candidate_id)


@router.post("/candidates/{candidate_id}/open-pending")
def open_pending(candidate_id: str, payload: OpenPendingIn, request: Request) -> dict[str, Any]:
    return burn_service.open_pending(
        candidate_id, _actor(request, payload.actor), payload.preferred_fire_uid
    )


@router.post("/candidates/{candidate_id}/sign-off")
def sign_off(candidate_id: str, payload: SignOffIn, request: Request) -> dict[str, Any]:
    return burn_service.sign_off(
        candidate_id,
        _actor(request, payload.actor),
        fire_uid=payload.fire_uid,
        draft_id=payload.draft_id,
        corrected_location=payload.corrected_location,
        note=payload.note,
        expected_revision=payload.expected_revision,
    )


@router.post("/candidates/{candidate_id}/reopen-handover")
def reopen_handover(candidate_id: str, payload: ReopenIn, request: Request) -> dict[str, Any]:
    return burn_service.reopen_handover(
        candidate_id, _actor(request, payload.actor), payload.receipt_no, payload.note
    )


@router.get("/source-receipts")
def source_receipts() -> dict[str, Any]:
    return {"items": burn_service.source_receipts()}


@router.get("/source-receipts/{receipt_no}")
def source_receipt_detail(receipt_no: str) -> dict[str, Any]:
    return burn_service.source_receipt(receipt_no)


@router.post("/handover-requests/{request_no}/advance")
def advance_handover(request_no: str, payload: AdvanceIn, request: Request) -> dict[str, Any]:
    return burn_service.advance_handover(
        request_no,
        _actor(request, payload.actor),
        payload.step,
        payload.session_token,
        payload.note,
    )


@router.post("/handover-requests/{request_no}/adopt-evidence")
def adopt_evidence(request_no: str, payload: AdoptIn, request: Request) -> dict[str, Any]:
    return burn_service.adopt_via_request(
        request_no, _actor(request, payload.actor), payload.photo_ids, payload.session_token
    )


@router.get("/supplements")
def list_supplements(fire_uid: str | None = None, candidate_id: str | None = None) -> dict[str, Any]:
    return {"items": burn_service.list_supplements(fire_uid=fire_uid, candidate_id=candidate_id)}


@router.get("/supplements/{supplement_no}")
def get_supplement(supplement_no: str) -> dict[str, Any]:
    return burn_service.get_supplement(supplement_no)


@router.post("/supplements/{supplement_no}/photos")
def deliver_photo(supplement_no: str, payload: PhotoIn, request: Request) -> dict[str, Any]:
    return burn_service.deliver_photo(supplement_no, _actor(request, payload.actor), payload.model_dump())


@router.post("/supplements/{supplement_no}/disconnect")
def disconnect_upload(supplement_no: str, payload: DisconnectIn, request: Request) -> dict[str, Any]:
    return burn_service.disconnect_upload(supplement_no, _actor(request, payload.actor))


@router.post("/supplements/{supplement_no}/restore")
def restore_supplement(supplement_no: str, payload: DisconnectIn, request: Request) -> dict[str, Any]:
    return burn_service.restore_supplement(supplement_no, _actor(request, payload.actor))


@router.post("/supplements/{supplement_no}/claim-evidence")
def claim_evidence(supplement_no: str, payload: ClaimIn, request: Request) -> dict[str, Any]:
    return burn_service.claim_evidence(
        supplement_no,
        _actor(request, payload.actor),
        fire_uid=payload.fire_uid,
        photo_ids=payload.photo_ids,
        receipt_no=payload.receipt_no,
        note=payload.note,
    )


@router.get("/pending-box")
def pending_box() -> dict[str, Any]:
    return burn_service.pending_box()


@router.get("/evidence-links")
def evidence_links() -> dict[str, Any]:
    return {"items": burn_service.evidence_links()}


@router.get("/events")
def events(limit: int = 200) -> dict[str, Any]:
    return {"items": burn_service.list_events(limit=limit)}
