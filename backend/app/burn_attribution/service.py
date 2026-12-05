"""过火评估归属定位与接手补报领域服务。

所有写操作都在 ``store.edit("burn_attribution_workflow")`` 事务内完成，
整份情景文档以单行 JSON 保存在通用 SQLite 仓库的 modules 表中。
服务层是唯一的业务判断位置：候选定位、签认、凭条/接手、照片幂等接收、
证据认领、修订乐观锁与角色授权都在这里。
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

from app.burn_attribution.errors import DomainError
from app.burn_attribution.fixture import fresh_doc
from app.store import store

MODULE = "burn_attribution_workflow"

ROLE_FIELD = "FIELD"
ROLE_ASSESSOR = "ASSESSOR"
ROLE_INTAKE = "INTAKE"

RECEIPT_PERMISSIONS = [
    "reopen_original_candidate_handover",
    "advance_handover",
    "review_source_receipt",
    "adopt_candidate_photos",
]

_CODE_RE = re.compile(r"FR\s*-?\s*0*(\d+)", re.IGNORECASE)
_REGION_KEYWORDS = ("北坡", "松岭", "河滩", "北山", "西沟", "北沟")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class BurnAttributionService:
    # ------------------------------------------------------------------ 基础
    def _state(self) -> dict[str, Any]:
        rows = store.rows(MODULE)
        if not rows or "doc" not in rows[0]:
            raise DomainError("过火归属情景数据未初始化", code="NOT_INITIALIZED", status_code=500)
        return rows[0]["doc"]

    @contextmanager
    def _transaction(self) -> Iterator[dict[str, Any]]:
        with store.edit(MODULE):
            state = store.rows(MODULE)[0]["doc"]
            yield state

    @staticmethod
    def _next_seq(state: dict[str, Any]) -> int:
        state["seq"] = int(state.get("seq", 1000)) + 1
        return state["seq"]

    @staticmethod
    def _event_seq(state: dict[str, Any]) -> int:
        return max(int(e.get("seq", 0)) for e in state.get("events", [])) + 1

    def _event(
        self,
        state: dict[str, Any],
        actor: dict[str, Any],
        event_type: str,
        ref: str,
        message: str,
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        event = {
            "seq": self._event_seq(state),
            "at": now_iso(),
            "actor_id": actor.get("id", "ANONYMOUS"),
            "actor_role": actor.get("role", "UNKNOWN"),
            "type": event_type,
            "ref": ref,
            "message": message,
            "detail": detail or {},
        }
        state.setdefault("events", []).append(event)
        return event

    def _actor(self, state: dict[str, Any], actor: dict[str, Any] | None) -> dict[str, Any]:
        raw = actor or {}
        aid = str(raw.get("id") or "ANONYMOUS")
        known = next((a for a in state.get("actors", []) if a["id"] == aid), None)
        role = raw.get("role") or (known["role"] if known else "UNKNOWN")
        name = raw.get("name") or (known["name"] if known else aid)
        return {"id": aid, "name": name, "role": role}

    @staticmethod
    def _require_role(actor: dict[str, Any], roles: set[str], action: str) -> None:
        if actor.get("role") not in roles:
            raise DomainError(
                f"身份「{actor.get('name', actor.get('id'))}」的角色"
                f"（{actor.get('role')}）无权执行「{action}」；"
                f"该动作限定角色：{'、'.join(sorted(roles))}。",
                code="FORBIDDEN_ROLE",
                status_code=403,
                extra={"required_roles": sorted(roles), "actual_role": actor.get("role")},
            )

    # ------------------------------------------------------------------ 查询
    def actors(self) -> list[dict[str, Any]]:
        return self._state()["actors"]

    def reset(self) -> dict[str, Any]:
        """把情景文档恢复成 FR-007 初始基线（验收脚本/前端重置按钮使用）。"""
        with store.edit(MODULE):
            records = store.rows(MODULE)
            records[0]["doc"] = fresh_doc()
            return {"ok": True, "message": "FR-007 跨年重名情景已重置为初始基线", "state": records[0]["doc"]}

    def overview(self) -> dict[str, Any]:
        state = self._state()
        return {
            "schema": state["schema"],
            "actors": state["actors"],
            "fire_sources": [self._fire_source_view(state, s) for s in state["fire_sources"]],
            "drafts": state["drafts"],
            "assessments": [self._assessment_view(state, a) for a in state["assessments"]],
            "candidates": state["candidates"],
            "source_receipts": state["source_receipts"],
            "supplements": [self._supplement_view(state, s) for s in state["supplements"]],
            "handover_receipts": state["handover_receipts"],
            "handover_requests": state["handover_requests"],
            "evidence_links": state["evidence_links"],
            "events": list(reversed(state["events"])),
        }

    def list_fire_sources(self, year: int | None = None, code: str | None = None) -> list[dict[str, Any]]:
        state = self._state()
        rows = state["fire_sources"]
        if year is not None:
            rows = [s for s in rows if int(s["year"]) == int(year)]
        if code:
            rows = [s for s in rows if s["code"].casefold() == code.strip().casefold()]
        return [self._fire_source_view(state, s) for s in rows]

    def get_fire_source(self, fire_uid: str) -> dict[str, Any]:
        state = self._state()
        source = self._find(state, "fire_sources", "fire_uid", fire_uid)
        return self._fire_source_view(state, source)

    def assessments_by_source(self, fire_uid: str) -> list[dict[str, Any]]:
        """已明确绑定火情的评估：只按真实火情来源 fire_uid 定位。

        另一个年份同简称的记录因为 fire_uid 不同，永远不会被带入。
        """
        state = self._state()
        self._find(state, "fire_sources", "fire_uid", fire_uid)
        return [
            self._assessment_view(state, a)
            for a in state["assessments"]
            if a.get("binding", {}).get("fire_uid") == fire_uid
        ]

    def list_assessments(self, fire_uid: str | None = None, mode: str | None = None) -> list[dict[str, Any]]:
        state = self._state()
        rows = state["assessments"]
        if fire_uid:
            rows = [a for a in rows if a.get("binding", {}).get("fire_uid") == fire_uid]
        if mode:
            rows = [a for a in rows if a.get("binding", {}).get("mode") == mode]
        return [self._assessment_view(state, a) for a in rows]

    def get_assessment(self, assessment_id: str) -> dict[str, Any]:
        state = self._state()
        return self._assessment_view(state, self._find(state, "assessments", "assessment_id", assessment_id))

    def origin_text(self, assessment_id: str) -> dict[str, Any]:
        """旧记录经办人核实原文：返回原始底稿文本，不做任何自动归属。"""
        state = self._state()
        assessment = self._find(state, "assessments", "assessment_id", assessment_id)
        doc = None
        doc_id = assessment.get("origin_doc_id") or assessment.get("binding", {}).get("draft_id")
        if doc_id:
            doc = next((d for d in state["drafts"] if d["draft_id"] == doc_id), None)
        return {
            "assessment_id": assessment_id,
            "assessment_title": assessment["title"],
            "manual_origin_check": bool(assessment.get("manual_origin_check")),
            "missing_fields": assessment.get("missing_fields", []),
            "source_count": assessment.get("source_count"),
            "origin_doc": doc,
            "origin_text": doc["origin_text"] if doc else None,
            "message": "请经办人核对原文后登记核实结论；系统不会依据简称自动选择同名火点。",
        }

    def record_origin_check(
        self, assessment_id: str, actor: dict[str, Any] | None, result: str, note: str | None
    ) -> dict[str, Any]:
        if result not in ("confirmed_year", "cannot_confirm"):
            raise DomainError("核实结论只能是 confirmed_year 或 cannot_confirm", code="BAD_REQUEST")
        with self._transaction() as state:
            person = self._actor(state, actor)
            self._require_role(person, {ROLE_ASSESSOR, ROLE_INTAKE}, "旧记录原文核实")
            assessment = self._find(state, "assessments", "assessment_id", assessment_id)
            assessment["origin_verified"] = result == "confirmed_year"
            assessment["origin_check"] = {
                "by": person["id"],
                "by_name": person["name"],
                "at": now_iso(),
                "result": result,
                "note": note or "",
            }
            receipt = self._find(state, "source_receipts", "receipt_no", assessment["source_receipt_no"])
            if result == "confirmed_year":
                receipt["state"] = "原文已核实·待人工归属判定"
                receipt["summary"] = "经办人已核对原文并确认年份/来源；仍需人工判定归属，系统未自动绑定。"
            else:
                receipt["state"] = "待原文核实"
                receipt["summary"] = "经办人核对原文后仍无法确认年份/来源，继续留在原文核实队列。"
            receipt["updated_at"] = now_iso()
            self._event(
                state,
                person,
                "origin_checked",
                assessment_id,
                f"{person['name']}完成旧记录原文核实：{result}",
                {"result": result, "note": note or ""},
            )
            return {
                "ok": True,
                "message": "原文核实结论已登记；该记录仍保持人工归属判定，系统未自动取同名项。",
                "assessment": self._assessment_view(state, assessment),
                "source_receipt": receipt,
            }

    def resolve_candidates(
        self, *, name: str | None = None, code: str | None = None, region: str | None = None
    ) -> dict[str, Any]:
        """候选定位：按稳定编码/林区检索真实火情来源，返回跨年后选，绝不自动选定。"""
        state = self._state()
        query = (name or code or "").strip()
        code_norm = self._normalize_code(code) if code else None
        match = _CODE_RE.search(query)
        if not code_norm and match:
            code_norm = f"FR-{int(match.group(1)):03d}"
        region_kw = region.strip() if region and region.strip() else None
        if not region_kw:
            region_kw = next((kw for kw in _REGION_KEYWORDS if kw in query), None)

        matched_sources = [
            s
            for s in state["fire_sources"]
            if (not code_norm or s["code"] == code_norm)
            and (
                not region_kw
                or s.get("region") == region_kw
                or region_kw in str(s.get("precise_location") or "")
                or region_kw in str(s.get("hand_filled_location") or "")
            )
        ]

        candidates: list[dict[str, Any]] = []
        for source in matched_sources:
            assessment = next(
                (a for a in state["assessments"] if a["assessment_id"] == source.get("bound_assessment_id")),
                None,
            )
            candidates.append(
                {
                    "fire_uid": source["fire_uid"],
                    "code": source["code"],
                    "year": source["year"],
                    "region": source["region"],
                    "display_name": source["display_name"],
                    "precise_location": source.get("precise_location"),
                    "source_status": source["status"],
                    "match_reasons": [
                        f"简称 {source['code']} 相同" if code_norm else "编码匹配",
                        f"林区“{source['region']}”匹配" if region_kw else "未按林区过滤",
                        f"年份 {source['year']}",
                    ],
                    "bound_assessment_id": source.get("bound_assessment_id"),
                    "bound_assessment_status": assessment["status"] if assessment else None,
                    "binding_mode": assessment["binding"]["mode"] if assessment else None,
                    "located_by_source": bool(
                        assessment and assessment.get("binding", {}).get("fire_uid") == source["fire_uid"]
                    ),
                }
            )

        def hand_matches(text: str) -> bool:
            text = str(text or "").replace(" ", "")
            if code_norm and code_norm.replace("-", "") not in text.replace("-", ""):
                return False
            if region_kw and region_kw not in text:
                return False
            return bool(query) or True

        pending_assessments = [
            self._assessment_view(state, a)
            for a in state["assessments"]
            if a.get("binding", {}).get("mode") in ("hand_name", "unresolved")
            and hand_matches(a.get("hand_name", ""))
        ]
        manual_verify = [
            {
                "assessment_id": a["assessment_id"],
                "title": a["title"],
                "hand_name": a.get("hand_name"),
                "missing_fields": a.get("missing_fields", ["fire_year"]),
                "source_count": a.get("source_count", 1),
                "origin_doc_id": a.get("origin_doc_id"),
                "auto_selected": False,
                "requires_manual_origin_check": True,
                "message": "缺火情年份或唯一来源的旧记录：请经办人调原文核实，系统不自动取第一个同名项。",
            }
            for a in state["assessments"]
            if a.get("manual_origin_check") and hand_matches(a.get("hand_name", ""))
        ]

        years = {int(c["year"]) for c in candidates}
        if len(years) > 1:
            mode = "cross_year_ambiguous"
        elif candidates:
            mode = "single_source_candidate"
        else:
            mode = "no_candidate"
        warnings: list[str] = []
        if mode == "cross_year_ambiguous":
            warnings.append(
                f"简称 {code_norm or 'FR-007'} 在 {sorted(years)} 多个年份各对应一个真实火点，"
                "手填名称不能唯一归属；必须经可信底稿签认，禁止按列表第一项自动绑定。"
            )
        if manual_verify:
            warnings.append("存在缺年份/单一来源旧记录，已转入原文核实队列，不参与自动候选绑定。")

        return {
            "query": query,
            "normalized_code": code_norm,
            "region": region_kw,
            "mode": mode,
            "auto_select": False,
            "selection_required": mode == "cross_year_ambiguous",
            "candidates": candidates,
            "pending_assessments": pending_assessments,
            "manual_verify": manual_verify,
            "warnings": warnings,
        }

    def candidate_detail(self, candidate_id: str) -> dict[str, Any]:
        state = self._state()
        return self._find(state, "candidates", "candidate_id", candidate_id)

    def source_receipts(self) -> list[dict[str, Any]]:
        return self._state()["source_receipts"]

    def source_receipt(self, receipt_no: str) -> dict[str, Any]:
        state = self._state()
        return self._find(state, "source_receipts", "receipt_no", receipt_no)

    def list_supplements(
        self, fire_uid: str | None = None, candidate_id: str | None = None
    ) -> list[dict[str, Any]]:
        state = self._state()
        rows = state["supplements"]
        if fire_uid:
            rows = [s for s in rows if s.get("fire_uid") == fire_uid]
        if candidate_id:
            rows = [s for s in rows if s.get("candidate_id") == candidate_id]
        return [self._supplement_view(state, s) for s in rows]

    def get_supplement(self, supplement_no: str) -> dict[str, Any]:
        state = self._state()
        return self._supplement_view(
            state, self._find(state, "supplements", "supplement_no", supplement_no)
        )

    def evidence_links(self) -> list[dict[str, Any]]:
        return self._state()["evidence_links"]

    def list_events(self, limit: int = 200) -> list[dict[str, Any]]:
        events = self._state()["events"]
        return list(reversed(events[-limit:]))

    def pending_box(self) -> dict[str, Any]:
        """待核箱：挂原候选号等待核实的照片补录 + 待归属/待原文评估队列。"""
        state = self._state()
        photo_supplements = [
            self._supplement_view(state, s)
            for s in state["supplements"]
            if s["kind"] == "candidate_evidence"
        ]
        assessment_queue = [
            self._assessment_view(state, a)
            for a in state["assessments"]
            if a["status"] in ("待归属核实", "待原文核实")
        ]
        return {
            "box": "过火证据待核箱",
            "generated_at": now_iso(),
            "photo_supplements": photo_supplements,
            "assessment_queue": assessment_queue,
            "summary": {
                "candidate_hung_supplements": len(photo_supplements),
                "pending_photos": sum(s["photo_count"] for s in photo_supplements),
                "manual_origin_assessments": sum(
                    1 for a in assessment_queue if a.get("manual_origin_check")
                ),
            },
        }

    # ------------------------------------------------------------------ 动作
    def open_pending(
        self, candidate_id: str, actor: dict[str, Any] | None, preferred_fire_uid: str | None
    ) -> dict[str, Any]:
        """甲在任一年份的 FR-007 候选上下文打开待核记录。

        两个年份上下文都解析到同一个原候选号与同一张原补录号，
        从入口上杜绝“按年份各开一套、照片分流”。
        """
        with self._transaction() as state:
            person = self._actor(state, actor)
            candidate = self._find(state, "candidates", "candidate_id", candidate_id)
            if preferred_fire_uid and not any(
                o["fire_uid"] == preferred_fire_uid for o in candidate["options"]
            ):
                raise DomainError(
                    f"候选 {candidate_id} 下不存在火情来源 {preferred_fire_uid}",
                    code="CANDIDATE_OPTION_NOT_FOUND",
                    status_code=404,
                )
            supplement = next(
                (
                    s
                    for s in state["supplements"]
                    if s.get("candidate_id") == candidate_id and s["kind"] == "candidate_evidence"
                ),
                None,
            )
            if supplement is None:
                raise DomainError("原候选号下没有已签发的照片补录号", code="SUPPLEMENT_NOT_FOUND", status_code=404)
            assessment = self._find(
                state, "assessments", "assessment_id", candidate["assessment_id"]
            )
            self._event(
                state,
                person,
                "pending_record_opened",
                candidate_id,
                f"{person['name']}在"
                f"「{preferred_fire_uid or '未指定年份'}」上下文打开过火评估待核记录，"
                f"沿用原补录号 {supplement['supplement_no']}",
                {
                    "preferred_fire_uid": preferred_fire_uid,
                    "supplement_no": supplement["supplement_no"],
                    "same_original_candidate": True,
                },
            )
            return {
                "ok": True,
                "message": "已打开待核记录；两个年份的 FR-007 上下文共用同一原候选号与原补录号。",
                "context_fire_uid": preferred_fire_uid,
                "candidate": candidate,
                "assessment": self._assessment_view(state, assessment),
                "supplement": self._supplement_view(state, supplement),
            }

    def sign_off(
        self,
        candidate_id: str,
        actor: dict[str, Any] | None,
        *,
        fire_uid: str,
        draft_id: str,
        corrected_location: str | None = None,
        note: str | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """乙的火情归属签认：独立动作，只改归属，不碰任何照片/补录写入。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            self._require_role(person, {ROLE_ASSESSOR}, "火情归属签认")
            candidate = self._find(state, "candidates", "candidate_id", candidate_id)

            existing = candidate.get("attribution")
            if existing and existing["fire_uid"] == fire_uid:
                return {
                    "ok": True,
                    "already_attributed": True,
                    "message": "该候选已由同一归属结论签认，不重复变更。",
                    "candidate": candidate,
                    "attribution": existing,
                }
            if existing:
                raise DomainError(
                    f"候选已签认归属 {existing['fire_uid']}，不能改签为 {fire_uid}；"
                    "如需更正请走归属更正流程并保留审计，不得静默改写。",
                    code="ALREADY_ATTRIBUTED",
                    status_code=409,
                    extra={"attributed_fire_uid": existing["fire_uid"]},
                )
            if expected_revision is not None and int(expected_revision) != int(
                candidate["association_revision"]
            ):
                raise DomainError(
                    "签认基于的候选修订号已过期，请刷新候选结果后重试。",
                    code="REVISION_MISMATCH",
                    status_code=409,
                    extra={
                        "expected_revision": expected_revision,
                        "current_revision": candidate["association_revision"],
                    },
                )

            source = self._find(state, "fire_sources", "fire_uid", fire_uid)
            if not any(o["fire_uid"] == fire_uid for o in candidate["options"]):
                raise DomainError(
                    f"火情来源 {fire_uid} 不在候选 {candidate_id} 的候选集合内，禁止跨候选签认。",
                    code="TARGET_NOT_A_CANDIDATE",
                    status_code=409,
                )
            draft = self._find(state, "drafts", "draft_id", draft_id)
            if draft.get("year") is None or int(draft["year"]) != int(source["year"]):
                raise DomainError(
                    f"可信底稿 {draft_id} 缺年份或年份（{draft.get('year')}）"
                    f"与目标火点年份（{source['year']}）不一致，不能作为今年火点的签认依据。",
                    code="DRAFT_YEAR_MISMATCH",
                    status_code=409,
                )
            if draft.get("fire_uid") and draft["fire_uid"] != fire_uid:
                raise DomainError("底稿已指向另一个火情来源，不能用于本次签认。", code="DRAFT_CONFLICT", status_code=409)
            location = (corrected_location or draft.get("location_text") or "").strip()
            if not location:
                raise DomainError("签认必须给出更正后的具体火点位置（可取自可信底稿）。", code="MISSING_LOCATION")

            new_revision = int(candidate["association_revision"]) + 1
            attribution = {
                "fire_uid": fire_uid,
                "year": source["year"],
                "by": person["id"],
                "by_name": person["name"],
                "draft_id": draft_id,
                "corrected_location": location,
                "note": note or "",
                "at": now_iso(),
                "revision": new_revision,
            }
            candidate["status"] = "已归属签认"
            candidate["association_revision"] = new_revision
            candidate["attribution"] = attribution

            source["status"] = "已归属确认"
            source["precise_location"] = location

            assessment = self._find(state, "assessments", "assessment_id", candidate["assessment_id"])
            assessment["status"] = "归属已确认"
            assessment["binding"] = {
                "mode": "attributed_source",
                "fire_uid": fire_uid,
                "candidate_id": candidate_id,
                "revision": new_revision,
                "bound_by": person["id"],
                "draft_id": draft_id,
                "at": attribution["at"],
            }

            receipt = self._find(state, "source_receipts", "receipt_no", assessment["source_receipt_no"])
            receipt["fire_uid"] = fire_uid
            receipt["year"] = source["year"]
            receipt["located_by"] = "attributed_signoff"
            receipt["attribution_verified"] = True
            receipt["state"] = "归属已核实·待接办补报"
            receipt["blockers"] = []
            receipt["summary"] = (
                f"乙依据可信底稿 {draft_id} 更正手填地点，签认归属 {source['display_name']}；"
                "先提交照片仍挂原补录号，需显式认领后才能作为该火情补报证据。"
            )
            receipt["updated_at"] = attribution["at"]

            self._event(
                state,
                person,
                "attribution_signoff",
                candidate_id,
                f"乙依据底稿 {draft_id} 完成归属签认：{candidate['query_name']} → "
                f"{source['display_name']}（修订 {new_revision}），更正位置：{location}",
                {
                    "fire_uid": fire_uid,
                    "draft_id": draft_id,
                    "corrected_location": location,
                    "revision": new_revision,
                    "note": note or "",
                    "photo_action": "未触发：照片补录与归属签认是两个独立动作",
                },
            )
            return {
                "ok": True,
                "message": (
                    f"归属签认完成：评估已按真实来源 {fire_uid} 定位到{source['year']}年北坡火点；"
                    "原补录号下的照片不会自动转入，须由原上传人甲或持凭条接报席显式认领。"
                ),
                "candidate": candidate,
                "attribution": attribution,
                "fire_source": self._fire_source_view(state, source),
                "assessment": self._assessment_view(state, assessment),
                "source_receipt": receipt,
                "evidence_notice": (
                    "先提交照片仍挂在原候选补录号 "
                    f"{next(s['supplement_no'] for s in state['supplements'] if s.get('candidate_id') == candidate_id)} "
                    "等待认领；系统不把照片静默写入任何火情案件。"
                ),
            }

    def issue_handover_receipt(self, assessment_id: str, actor: dict[str, Any] | None) -> dict[str, Any]:
        """接报席根据过火评估候选结果领取评估补报接手凭条。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            self._require_role(person, {ROLE_INTAKE}, "领取评估补报接手凭条")
            assessment = self._find(state, "assessments", "assessment_id", assessment_id)
            binding = assessment.get("binding", {})
            candidate = (
                self._find(state, "candidates", "candidate_id", binding["candidate_id"])
                if binding.get("candidate_id")
                else None
            )
            supplement = next(
                (s for s in state["supplements"] if s.get("assessment_id") == assessment_id),
                None,
            )
            seq = self._next_seq(state)
            receipt = {
                "receipt_no": f"HR-{seq}",
                "kind": "burn_assessment_supplement_handover",
                "assessment_id": assessment_id,
                "candidate_id": binding.get("candidate_id"),
                "supplement_no": supplement["supplement_no"] if supplement else None,
                "fire_uid": binding.get("fire_uid"),
                "association_revision": candidate["association_revision"] if candidate else binding.get("revision", 0),
                "holder_id": person["id"],
                "holder_name": person["name"],
                "holder_role": ROLE_INTAKE,
                "permissions": RECEIPT_PERMISSIONS,
                "status": "有效",
                "issued_at": now_iso(),
                "lineage": "from_candidate:" + str(binding.get("candidate_id") or assessment_id),
            }
            state["handover_receipts"].append(receipt)
            self._event(
                state,
                person,
                "handover_receipt_issued",
                receipt["receipt_no"],
                f"接报席{person['name']}就评估 {assessment_id} 领取评估补报接手凭条 "
                f"{receipt['receipt_no']}（归属修订 {receipt['association_revision']}）",
                {
                    "assessment_id": assessment_id,
                    "candidate_id": receipt["candidate_id"],
                    "fire_uid": receipt["fire_uid"],
                    "supplement_no": receipt["supplement_no"],
                },
            )
            return {"ok": True, "message": "评估补报接手凭条已签发，请凭条从原候选重新打开接手请求。", "receipt": receipt}

    def reopen_handover(
        self,
        candidate_id: str,
        actor: dict[str, Any] | None,
        receipt_no: str | None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """从原候选重新打开接手请求（接报席凭有效凭条）。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            self._require_role(person, {ROLE_INTAKE}, "从原候选重新打开接手请求")
            candidate = self._find(state, "candidates", "candidate_id", candidate_id)
            if not receipt_no:
                raise DomainError("重新打开接手请求必须出示评估补报接手凭条 receipt_no。", code="RECEIPT_REQUIRED")
            receipt = self._find(state, "handover_receipts", "receipt_no", receipt_no)
            if receipt.get("status") != "有效":
                raise DomainError(f"凭条 {receipt_no} 已失效。", code="RECEIPT_INVALID", status_code=409)
            if receipt.get("candidate_id") != candidate_id:
                raise DomainError("凭条与原候选号不一致，不能跨候选打开接手请求。", code="RECEIPT_MISMATCH", status_code=409)
            if receipt.get("holder_id") != person["id"]:
                raise DomainError(
                    f"凭条 {receipt_no} 签发给 {receipt.get('holder_name')}，"
                    f"当前身份 {person['name']} 不能使用。",
                    code="RECEIPT_HOLDER_MISMATCH",
                    status_code=403,
                )
            current_rev = int(candidate["association_revision"])
            if int(receipt.get("association_revision", -1)) != current_rev:
                raise DomainError(
                    "凭条对应的候选修订已过期（归属可能刚被他人签认/变更），请按最新候选结果重新领条。",
                    code="RECEIPT_STALE",
                    status_code=409,
                    extra={
                        "receipt_revision": receipt.get("association_revision"),
                        "current_revision": current_rev,
                        "current_fire_uid": (candidate.get("attribution") or {}).get("fire_uid"),
                    },
                )

            # 原候选下尚未完结的旧请求一律标记被取代（含变更前的陈旧会话）。
            for old in state["handover_requests"]:
                if old.get("candidate_id") == candidate_id and old["state"] in ("待继续", "办理中"):
                    old["state"] = "已被重新打开取代"
                    old["superseded_by"] = None  # 新单号生成后回填

            seq = self._next_seq(state)
            request_no = f"HO-{seq}"
            token = f"TOK-HO-{seq}"
            supplement = next(
                (s for s in state["supplements"] if s.get("candidate_id") == candidate_id), None
            )
            request = {
                "request_no": request_no,
                "origin": "original_candidate",
                "candidate_id": candidate_id,
                "assessment_id": candidate["assessment_id"],
                "supplement_no": supplement["supplement_no"] if supplement else None,
                "receipt_no": receipt_no,
                "opened_by": person["id"],
                "opened_by_name": person["name"],
                "opened_at": now_iso(),
                "binding_revision": current_rev,
                "fire_uid": (candidate.get("attribution") or {}).get("fire_uid"),
                "state": "待继续",
                "session_token": token,
                "progress": [],
                "superseded_by": None,
            }
            state["handover_requests"].append(request)
            for old in state["handover_requests"]:
                if old.get("candidate_id") == candidate_id and old["state"] == "已被重新打开取代":
                    old["superseded_by"] = request_no
            self._event(
                state,
                person,
                "handover_reopened",
                request_no,
                f"接报席{person['name']}凭 {receipt_no} 从原候选 {candidate_id} 重新打开接手请求"
                f"（绑定修订 {current_rev}，目标 {request['fire_uid']}）",
                {"receipt_no": receipt_no, "binding_revision": current_rev, "note": note or ""},
            )
            return {
                "ok": True,
                "message": "已从原候选重新打开接手请求，绑定当前归属修订；可继续办理评估补报。",
                "request": request,
                "receipt": receipt,
                "candidate": candidate,
            }

    def advance_handover(
        self,
        request_no: str,
        actor: dict[str, Any] | None,
        step: str,
        session_token: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """推进接手请求；修订不一致时拒绝任何写入（防关联变更静默串案）。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            request = self._find(state, "handover_requests", "request_no", request_no)
            self._require_role(person, {ROLE_INTAKE}, "推进评估补报接手请求")
            if person["id"] != request.get("opened_by"):
                raise DomainError(
                    f"接手请求 {request_no} 由 {request.get('opened_by_name')} 持有，"
                    f"{person['name']} 无权继续；现场补录经办人可继续自己的照片上传与认领，但不能代行接报席接手。",
                    code="FORBIDDEN_HANDOVER_HOLDER",
                    status_code=403,
                )
            if session_token is not None and session_token != request.get("session_token"):
                raise DomainError("接手会话令牌无效，拒绝写入。", code="SESSION_TOKEN_INVALID", status_code=403)

            candidate = self._find(state, "candidates", "candidate_id", request["candidate_id"])
            current_rev = int(candidate["association_revision"])
            if int(request["binding_revision"]) != current_rev:
                current_fire = (candidate.get("attribution") or {}).get("fire_uid")
                raise DomainError(
                    "一次补报开始后关联已被他人变更：本接手请求仍绑定修订 "
                    f"{request['binding_revision']}（目标 {request.get('fire_uid') or '未确定'}），"
                    f"当前候选修订为 {current_rev}（归属 {current_fire}）。"
                    "系统不能把本次补报静默写入另一火情；请从原候选重新打开接手请求。",
                    code="ASSOCIATION_CHANGED",
                    status_code=409,
                    extra={
                        "request_revision": request["binding_revision"],
                        "current_revision": current_rev,
                        "request_fire_uid": request.get("fire_uid"),
                        "current_fire_uid": current_fire,
                        "new_request_hint": "POST /api/burn-attribution/candidates/"
                        f"{request['candidate_id']}/reopen-handover",
                    },
                )

            if request["state"] == "已提交":
                raise DomainError("接手请求已提交，不能重复推进。", code="REQUEST_COMPLETED", status_code=409)

            assessment = self._find(state, "assessments", "assessment_id", request["assessment_id"])
            receipt = self._find(state, "source_receipts", "receipt_no", assessment["source_receipt_no"])

            if step == "continue":
                request["state"] = "办理中"
                assessment["status"] = "补报办理中"
                receipt["state"] = "接办补报中"
                message = "接报席已继续办理该评估的补报。"
            elif step == "submit":
                has_evidence = any(
                    link.get("assessment_id") == assessment["assessment_id"]
                    for link in state["evidence_links"]
                )
                if not has_evidence:
                    raise DomainError(
                        "提交补报前必须先完成现场证据认领：先提交的照片仍在原补录号下，"
                        "需原上传人或持凭条接报席显式认领为该火情证据。",
                        code="EVIDENCE_NOT_CLAIMED",
                        status_code=409,
                    )
                request["state"] = "已提交"
                assessment["status"] = "补报已提交"
                receipt["state"] = "补报已提交（证据已认领）"
                message = "评估补报已按正确归属火情提交。"
            else:
                raise DomainError(f"未知推进步骤：{step}", code="BAD_REQUEST")

            receipt["updated_at"] = now_iso()
            request.setdefault("progress", []).append(
                {"at": now_iso(), "actor": person["id"], "step": step, "note": note or ""}
            )
            self._event(
                state,
                person,
                "handover_advanced",
                request_no,
                f"接手请求 {request_no} 推进到 {request['state']}（{step}）。{note or ''}",
                {"step": step, "binding_revision": current_rev, "note": note or ""},
            )
            return {
                "ok": True,
                "message": message,
                "request": request,
                "assessment": self._assessment_view(state, assessment),
                "source_receipt": receipt,
            }

    def create_fire_supplement(self, fire_uid: str, actor: dict[str, Any] | None, note: str | None) -> dict[str, Any]:
        """路径B：从已确认归属的新火情直接发起一张全新现场补报单（初始无照片）。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            self._require_role(person, {ROLE_FIELD, ROLE_INTAKE, ROLE_ASSESSOR}, "从火情发起现场补报")
            source = self._find(state, "fire_sources", "fire_uid", fire_uid)
            if source["status"] == "待归属签认":
                raise DomainError(
                    f"{source['display_name']} 尚未完成归属签认，不能从该火情发起补报；"
                    "现场照片应先挂原候选号等待核实。",
                    code="FIRE_NOT_ATTRIBUTED",
                    status_code=409,
                )
            seq = self._next_seq(state)
            supplement_no = f"BL-{seq:04d}"
            assessment = next(
                (a for a in state["assessments"] if a["assessment_id"] == source.get("bound_assessment_id")),
                None,
            )
            candidate_id = assessment.get("binding", {}).get("candidate_id") if assessment else None
            candidate = (
                self._find(state, "candidates", "candidate_id", candidate_id) if candidate_id else None
            )
            supplement = {
                "supplement_no": supplement_no,
                "kind": "fire_field",
                "title": f"从{source['display_name']}发起的现场补报",
                "owner_id": person["id"],
                "owner_name": person["name"],
                "candidate_id": None,
                "assessment_id": source.get("bound_assessment_id"),
                "fire_uid": fire_uid,
                "binding_revision": candidate["association_revision"] if candidate else 0,
                "status": "待上传",
                "expected_photo_count": None,
                "received": [],
                "duplicate_ack_count": 0,
                "upload_session": {"session_id": f"UP-{supplement_no}", "connected": True, "last_seq": 0},
                "claim": None,
                "created_at": now_iso(),
                "updated_at": now_iso(),
                "note": note or "从已确认火情发起的新补报单；不会自动带入原候选号下的照片。",
            }
            state["supplements"].append(supplement)
            self._event(
                state,
                person,
                "fire_supplement_created",
                supplement_no,
                f"{person['name']}从 {source['display_name']} 发起新的现场补报 {supplement_no}（初始无照片）。",
                {"fire_uid": fire_uid, "note": note or ""},
            )
            return {
                "ok": True,
                "message": "已从新火情发起现场补报单；它是一张空单，原候选照片不会静默流入。",
                "supplement": self._supplement_view(state, supplement),
                "fire_source": self._fire_source_view(state, source),
            }

    def deliver_photo(
        self,
        supplement_no: str,
        actor: dict[str, Any] | None,
        photo: dict[str, Any],
    ) -> dict[str, Any]:
        """接收一张照片片段；按幂等键/照片号 + 哈希保证只接收一次。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            supplement = self._find(state, "supplements", "supplement_no", supplement_no)
            if person["id"] != supplement.get("owner_id") and person["role"] != ROLE_INTAKE:
                raise DomainError(
                    f"只有补录号持有人 {supplement.get('owner_name')} 或接报席可以向 {supplement_no} 上传照片。",
                    code="UPLOAD_FORBIDDEN",
                    status_code=403,
                )
            session = supplement.setdefault("upload_session", {})
            if not session.get("connected", True):
                raise DomainError(
                    "上传通道已断开，本次片段未接收；请先恢复原补录（沿用原补录号）再续传。",
                    code="UPLOAD_SESSION_DISCONNECTED",
                    status_code=409,
                    extra={"supplement_no": supplement_no},
                )

            photo_id = str(photo.get("photo_id") or "").strip()
            sha = str(photo.get("sha256") or "").strip().lower()
            if not photo_id:
                raise DomainError("照片片段缺少 photo_id。", code="BAD_REQUEST")
            if not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise DomainError("照片片段缺少合法的 sha256（64位十六进制）。", code="BAD_REQUEST")
            seq = int(photo.get("seq") or 0)
            idem_key = str(photo.get("idempotency_key") or f"{supplement_no}:{photo_id}")

            existing = next(
                (
                    p
                    for p in supplement["received"]
                    if p.get("idempotency_key") == idem_key or p.get("photo_id") == photo_id
                ),
                None,
            )
            if existing is not None:
                if existing.get("sha256") != sha:
                    raise DomainError(
                        f"照片 {photo_id} 的内容哈希与已接收片段不一致，拒绝覆盖。",
                        code="PHOTO_CONTENT_CONFLICT",
                        status_code=409,
                    )
                supplement["duplicate_ack_count"] = int(supplement.get("duplicate_ack_count", 0)) + 1
                supplement["updated_at"] = now_iso()
                self._event(
                    state,
                    person,
                    "photo_delivery_duplicate",
                    existing["receipt_no"],
                    f"重复片段 {photo_id} 按幂等键 {idem_key} 确认，未重复接收（补录号 {supplement_no}）。",
                    {"photo_id": photo_id, "idempotency_key": idem_key, "supplement_no": supplement_no},
                )
                return {
                    "ok": True,
                    "duplicate": True,
                    "message": "重复上传已按幂等键确认：该照片只接收一次。",
                    "photo": existing,
                    "receipt_no": existing["receipt_no"],
                    "supplement": self._supplement_view(state, supplement),
                }

            receipt_no = f"PR-{self._next_seq(state)}"
            record = {
                "photo_id": photo_id,
                "seq": seq,
                "filename": str(photo.get("filename") or photo_id),
                "sha256": sha,
                "size": photo.get("size"),
                "idempotency_key": idem_key,
                "receipt_no": receipt_no,
                "received_at": now_iso(),
                "receipt_count": 1,
            }
            supplement["received"].append(record)
            session["last_seq"] = max(int(session.get("last_seq", 0)), seq)
            expected = supplement.get("expected_photo_count")
            if expected and len(supplement["received"]) >= int(expected):
                supplement["status"] = "上传完成"
            elif supplement["status"] in ("待上传", "已恢复"):
                supplement["status"] = "上传中"
            supplement["updated_at"] = now_iso()
            self._event(
                state,
                person,
                "photo_received",
                receipt_no,
                f"接收到照片 {photo_id}（{record['filename']}，序号{seq}）→ 补录号 {supplement_no}，"
                f"累计 {len(supplement['received'])}/{expected or '?'}；照片仍挂原补录号。",
                {
                    "photo_id": photo_id,
                    "receipt_no": receipt_no,
                    "sha256": sha,
                    "supplement_no": supplement_no,
                    "fire_uid": supplement.get("fire_uid"),
                },
            )
            return {
                "ok": True,
                "duplicate": False,
                "message": f"照片 {photo_id} 已接收并出具回执 {receipt_no}。",
                "photo": record,
                "receipt_no": receipt_no,
                "supplement": self._supplement_view(state, supplement),
            }

    def disconnect_upload(self, supplement_no: str, actor: dict[str, Any] | None) -> dict[str, Any]:
        with self._transaction() as state:
            person = self._actor(state, actor)
            supplement = self._find(state, "supplements", "supplement_no", supplement_no)
            if person["id"] != supplement.get("owner_id") and person["role"] != ROLE_INTAKE:
                raise DomainError("只有补录号持有人或接报席可以操作上传通道。", code="UPLOAD_FORBIDDEN", status_code=403)
            supplement.setdefault("upload_session", {})["connected"] = False
            supplement["status"] = "上传中断"
            supplement["updated_at"] = now_iso()
            self._event(
                state,
                person,
                "upload_disconnected",
                supplement_no,
                f"补录号 {supplement_no} 上传通道断开；已接收 {len(supplement['received'])} 张照片保持不变。",
                {"received_count": len(supplement["received"])},
            )
            return {"ok": True, "message": "上传已断开；原补录与已收照片已持久化，可恢复后续传。",
                    "supplement": self._supplement_view(state, supplement)}

    def restore_supplement(self, supplement_no: str, actor: dict[str, Any] | None) -> dict[str, Any]:
        """断开后恢复原补录：沿用同一个补录号，不新建补录单。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            supplement = self._find(state, "supplements", "supplement_no", supplement_no)
            if person["id"] != supplement.get("owner_id") and person["role"] != ROLE_INTAKE:
                raise DomainError("只有补录号持有人或接报席可以恢复补录。", code="UPLOAD_FORBIDDEN", status_code=403)
            received_count = len(supplement["received"])
            supplement.setdefault("upload_session", {})["connected"] = True
            expected = supplement.get("expected_photo_count")
            supplement["status"] = "上传完成" if expected and received_count >= int(expected) else "上传中"
            supplement["updated_at"] = now_iso()
            self._event(
                state,
                person,
                "supplement_restored",
                supplement_no,
                f"恢复原补录号 {supplement_no}（不换号、不新建），已收 {received_count} 张照片完整保留。",
                {"same_supplement_no": supplement_no, "received_count": received_count},
            )
            view = self._supplement_view(state, supplement)
            view["same_record"] = True
            view["restored_received_count"] = received_count
            return {"ok": True, "message": f"已恢复原补录 {supplement_no}，已收 {received_count} 张照片不变。",
                    "supplement": view}

    def claim_evidence(
        self,
        supplement_no: str,
        actor: dict[str, Any] | None,
        *,
        fire_uid: str,
        photo_ids: list[str] | None = None,
        receipt_no: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """显式认领：把先提交照片据为已签认火情的补报证据（唯一的转入入口）。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            return self._claim_evidence_core(
                state,
                person,
                supplement_no,
                fire_uid=fire_uid,
                photo_ids=photo_ids,
                receipt_no=receipt_no,
                note=note,
            )

    def _claim_evidence_core(
        self,
        state: dict[str, Any],
        person: dict[str, Any],
        supplement_no: str,
        *,
        fire_uid: str,
        photo_ids: list[str] | None = None,
        receipt_no: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """认领逻辑核心：操作已开启事务的 state，避免嵌套写事务。"""
        supplement = self._find(state, "supplements", "supplement_no", supplement_no)
        if supplement.get("kind") != "candidate_evidence" or not supplement.get("candidate_id"):
            raise DomainError("该补录单不是挂原候选号的照片补录，无需认领。", code="NOT_CANDIDATE_SUPPLEMENT")
        candidate = self._find(
            state, "candidates", "candidate_id", supplement["candidate_id"]
        )
        attribution = candidate.get("attribution")
        if candidate["status"] != "已归属签认" or not attribution:
            raise DomainError(
                "原候选尚未完成火情归属签认；照片继续挂原候选号等待核实，不能认领为某火情证据。",
                code="CANDIDATE_NOT_ATTRIBUTED",
                status_code=409,
            )
        attributed_fire = attribution["fire_uid"]
        if fire_uid != attributed_fire:
            target = self._find(state, "fire_sources", "fire_uid", fire_uid)
            attributed_source = self._find(state, "fire_sources", "fire_uid", attributed_fire)
            raise DomainError(
                f"原候选已签认归属「{attributed_source['display_name']}」，"
                f"不能把先提交的照片认领到「{target['display_name']}」；"
                "晚到片段不得为另一个年份/火点默默办结。",
                code="CLAIM_TARGET_MISMATCH",
                status_code=409,
                extra={"attributed_fire_uid": attributed_fire, "requested_fire_uid": fire_uid},
            )

        is_owner = person["id"] == supplement.get("owner_id")
        valid_receipt = self._find_valid_receipt(state, candidate_id=candidate["candidate_id"],
                                                holder_id=person["id"], receipt_no=receipt_no,
                                                current_revision=candidate["association_revision"])
        if not is_owner and valid_receipt is None:
            raise DomainError(
                "只有原补录号持有人（甲）或持有效《评估补报接手凭条》的接报席可以认领这些照片；"
                f"身份 {person['name']} 不在授权范围内，系统不代为认领。",
                code="CLAIM_FORBIDDEN",
                status_code=403,
            )

        selected = supplement["received"]
        if photo_ids:
            wanted = set(photo_ids)
            selected = [p for p in selected if p["photo_id"] in wanted]
            missing = wanted - {p["photo_id"] for p in selected}
            if missing:
                raise DomainError(f"待认领照片不在补录号中：{sorted(missing)}", code="PHOTO_NOT_FOUND", status_code=404)
        if not selected:
            raise DomainError("补录号下还没有已接收照片，无可认领证据。", code="NO_PHOTOS", status_code=409)

        if supplement.get("claim") and supplement["claim"].get("fire_uid") == fire_uid:
            link = self._find(state, "evidence_links", "link_no", supplement["claim"]["link_no"])
            self._event(
                state, person, "evidence_claim_repeated", link["link_no"],
                f"{person['name']}重复发起认领，沿用证据链接 {link['link_no']}，不重复建链。",
                {"supplement_no": supplement_no},
            )
            return {
                "ok": True,
                "already_claimed": True,
                "message": "照片已显式认领过，沿用同一证据链接（照片仍只存储一份）。",
                "link": link,
                "supplement": self._supplement_view(state, supplement),
                "fire_source": self._fire_source_view(state, self._find(state, "fire_sources", "fire_uid", fire_uid)),
            }

        mode = "owner_claim" if is_owner and valid_receipt is None else "desk_adopt"
        link_no = f"EL-{self._next_seq(state)}"
        link = {
            "link_no": link_no,
            "supplement_no": supplement_no,
            "candidate_id": candidate["candidate_id"],
            "assessment_id": supplement["assessment_id"],
            "fire_uid": fire_uid,
            "photo_ids": [p["photo_id"] for p in selected],
            "photo_receipt_nos": [p["receipt_no"] for p in selected],
            "sha256": [p["sha256"] for p in selected],
            "claimant_id": person["id"],
            "claimant_name": person["name"],
            "claimant_role": person["role"],
            "mode": mode,
            "receipt_no": valid_receipt["receipt_no"] if valid_receipt else None,
            "note": note or "",
            "claimed_at": now_iso(),
            "storage": "reference_only",
        }
        state["evidence_links"].append(link)
        supplement["claim"] = {
            "link_no": link_no,
            "fire_uid": fire_uid,
            "claimant_id": person["id"],
            "claimant_name": person["name"],
            "mode": mode,
            "receipt_no": link["receipt_no"],
            "claimed_at": link["claimed_at"],
        }
        assessment = self._find(state, "assessments", "assessment_id", supplement["assessment_id"])
        if link_no not in assessment.setdefault("evidence_link_nos", []):
            assessment["evidence_link_nos"].append(link_no)
        receipt = self._find(state, "source_receipts", "receipt_no", assessment["source_receipt_no"])
        if receipt["state"] in ("归属已核实·待接办补报", "接办补报中"):
            receipt["state"] = "证据已认领·可提交补报"
        receipt["updated_at"] = now_iso()
        self._event(
            state,
            person,
            "evidence_claimed",
            link_no,
            f"{person['name']}（{mode}）将原补录号 {supplement_no} 的 "
            f"{len(selected)} 张先提交照片显式认领为 {attribution['fire_uid']} 补报证据；"
            "照片不复制、不移动，仅建立可审计引用。",
            {
                "link_no": link_no,
                "fire_uid": fire_uid,
                "photo_ids": link["photo_ids"],
                "mode": mode,
                "receipt_no": link["receipt_no"],
            },
        )
        return {
            "ok": True,
            "already_claimed": False,
            "message": (
                f"已由{person['name']}（{'原上传人认领' if mode == 'owner_claim' else '接报席凭条援引'}）"
                f"把 {len(selected)} 张照片认领为 {fire_uid} 的补报证据；"
                "其他年份同简称火情不会获得这些照片。"
            ),
            "link": link,
            "supplement": self._supplement_view(state, supplement),
            "fire_source": self._fire_source_view(state, self._find(state, "fire_sources", "fire_uid", fire_uid)),
        }

    def adopt_via_request(
        self,
        request_no: str,
        actor: dict[str, Any] | None,
        photo_ids: list[str] | None = None,
        session_token: str | None = None,
    ) -> dict[str, Any]:
        """接报席在接手请求下凭凭条援引候选照片（路径A的继续办理动作）。"""
        with self._transaction() as state:
            person = self._actor(state, actor)
            request = self._find(state, "handover_requests", "request_no", request_no)
            self._require_role(person, {ROLE_INTAKE}, "接报席援引照片证据")
            if person["id"] != request.get("opened_by"):
                raise DomainError("只有该接手请求的持有接报席可以援引证据。", code="FORBIDDEN_HANDOVER_HOLDER", status_code=403)
            if session_token is not None and session_token != request.get("session_token"):
                raise DomainError("接手会话令牌无效。", code="SESSION_TOKEN_INVALID", status_code=403)
            candidate = self._find(state, "candidates", "candidate_id", request["candidate_id"])
            if int(request["binding_revision"]) != int(candidate["association_revision"]):
                raise DomainError(
                    "接手请求绑定修订已过期，不能援引证据；请从原候选重新打开接手请求。",
                    code="ASSOCIATION_CHANGED",
                    status_code=409,
                    extra={"request_revision": request["binding_revision"],
                           "current_revision": candidate["association_revision"]},
                )
            result = self._claim_evidence_core(
                state,
                person,
                request["supplement_no"],
                fire_uid=request["fire_uid"],
                photo_ids=photo_ids,
                receipt_no=request.get("receipt_no"),
                note=f"经接手请求 {request_no} 援引",
            )
            if result.get("already_claimed"):
                self._event(
                    state, person, "desk_adoption_confirmed", request_no,
                    f"接报席{person['name']}确认援引证据链接 {result['link']['link_no']} 到接手请求 {request_no}。",
                    {"link_no": result["link"]["link_no"]},
                )
                result["adoption_recorded"] = True
            return result

    # ------------------------------------------------------------------ 视图/查找
    @staticmethod
    def _find(state: dict[str, Any], collection: str, key: str, value: str) -> dict[str, Any]:
        row = next((item for item in state.get(collection, []) if str(item.get(key)) == str(value)), None)
        if row is None:
            raise DomainError(f"{collection} 中找不到 {key}={value}", code="NOT_FOUND", status_code=404)
        return row

    @staticmethod
    def _normalize_code(code: str | None) -> str | None:
        if not code:
            return None
        match = _CODE_RE.search(code)
        if match:
            return f"FR-{int(match.group(1)):03d}"
        return code.strip().upper()

    def _find_valid_receipt(
        self,
        state: dict[str, Any],
        *,
        candidate_id: str,
        holder_id: str,
        receipt_no: str | None,
        current_revision: int,
    ) -> dict[str, Any] | None:
        receipts = state.get("handover_receipts", [])
        if receipt_no:
            receipt = next((r for r in receipts if r["receipt_no"] == receipt_no), None)
            if (
                receipt
                and receipt.get("status") == "有效"
                and receipt.get("candidate_id") == candidate_id
                and receipt.get("holder_id") == holder_id
                and int(receipt.get("association_revision", -1)) == int(current_revision)
            ):
                return receipt
            return None
        return next(
            (
                r
                for r in reversed(receipts)
                if r.get("status") == "有效"
                and r.get("candidate_id") == candidate_id
                and r.get("holder_id") == holder_id
                and int(r.get("association_revision", -1)) == int(current_revision)
            ),
            None,
        )

    def _fire_source_view(self, state: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
        links = [l for l in state.get("evidence_links", []) if l.get("fire_uid") == source["fire_uid"]]
        return {
            **source,
            "located_assessments": [
                a["assessment_id"]
                for a in state["assessments"]
                if a.get("binding", {}).get("fire_uid") == source["fire_uid"]
            ],
            "evidence_link_count": len(links),
            "evidence_photo_count": sum(len(l.get("photo_ids", [])) for l in links),
            "evidence_link_nos": [l["link_no"] for l in links],
        }

    @staticmethod
    def _assessment_view(state: dict[str, Any], assessment: dict[str, Any]) -> dict[str, Any]:
        receipt = next(
            (r for r in state.get("source_receipts", []) if r["receipt_no"] == assessment.get("source_receipt_no")),
            None,
        )
        return {
            **assessment,
            "source_receipt": receipt,
        }

    @staticmethod
    def _supplement_view(state: dict[str, Any], supp: dict[str, Any]) -> dict[str, Any]:
        received = supp.get("received", [])
        photo_ids = [p["photo_id"] for p in received]
        if supp.get("claim"):
            attribution_state = "已显式认领为火情补报证据"
        elif supp.get("fire_uid"):
            attribution_state = "已直接绑定火情"
        else:
            candidate = next(
                (c for c in state.get("candidates", []) if c["candidate_id"] == supp.get("candidate_id")),
                None,
            )
            attribution_state = (
                "归属已签认·照片待显式认领"
                if candidate and candidate.get("attribution")
                else "待归属核实（照片挂原候选号）"
            )
        return {
            **supp,
            "photo_count": len(received),
            "unique_photo_count": len(set(photo_ids)),
            "stored_receipt_count": sum(int(p.get("receipt_count", 1)) for p in received),
            "photo_ids": photo_ids,
            "attribution_state": attribution_state,
        }


burn_service = BurnAttributionService()
