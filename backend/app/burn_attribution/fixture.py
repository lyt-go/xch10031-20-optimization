"""FR-007 跨年重名情景的初始数据（验收脚本与前端专席共用同一份基线）。

情景骨架（与任务叙述一一对应）：

* 2025、2026 两年北坡火情共用简称 ``FR-007``，各有稳定来源标识；
* 2025 年评估已按真实火情来源显式绑定、已经办结（来源回执=已办）；
* 2026 年评估只有手填名称“北坡FR-007”，缺年份，落入跨年后选；
* 另有一条缺火情年份、仅单一来源的旧评估，必须走原文核实，禁止自动取首项；
* 甲（JIA，现场补录经办人）已领到挂在原候选号上的补录号
  ``BL-2026-BP07-001``，初始尚无照片（验收时上传一半）；
* 接报席丙（INTAKE_BING）在候选建档时开过一个停留在关联修订 0 的
  接手请求 ``HO-2026-0001``，用于验证归属变更后的陈旧写入拦截；
* 乙（YI，评估分析师）持有 2026 年可信底稿，待签认今年具体火点。
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

SEED_AT = "2026-12-05T09:00:00"


def build_fr007_doc() -> dict[str, Any]:
    """返回一份全新的情景文档（深拷贝由调用方/存储层保证）。"""
    return {
        "schema": "burn-attribution/v1",
        "module": "burn_attribution_workflow",
        "created_at": SEED_AT,
        "seq": 1000,
        "actors": [
            {
                "id": "JIA",
                "name": "甲",
                "role": "FIELD",
                "role_label": "现场补录经办人",
                "title": "北坡现场照片补录",
            },
            {
                "id": "YI",
                "name": "乙",
                "role": "ASSESSOR",
                "role_label": "过火评估分析师",
                "title": "底稿核实与火情归属签认",
            },
            {
                "id": "INTAKE_BING",
                "name": "丙",
                "role": "INTAKE",
                "role_label": "接报席",
                "title": "评估补报接手办理",
            },
            {
                "id": "DING",
                "name": "丁",
                "role": "FIELD",
                "role_label": "巡护队员",
                "title": "其他现场人员（非补录号持有人）",
            },
        ],
        # 真实火情来源：定位只认 fire_uid，不认手填简称。
        "fire_sources": [
            {
                "fire_uid": "FS-FR007-2025",
                "code": "FR-007",
                "year": 2025,
                "region": "北坡",
                "display_name": "北坡 FR-007（2025年）",
                "precise_location": "北坡西沟三道梁（E116.310, N39.872）",
                "hand_filled_location": "北坡",
                "status": "已确认结案",
                "source_docs": ["DRAFT-2025-BP007"],
                "bound_assessment_id": "BA-2025-FR007",
                "note": "2025年北坡火情，档案完整、评估已办结。",
            },
            {
                "fire_uid": "FS-FR007-2026",
                "code": "FR-007",
                "year": 2026,
                "region": "北坡",
                "display_name": "北坡 FR-007（2026年）",
                "precise_location": None,
                "hand_filled_location": "北坡（手填，未注沟位与年份）",
                "status": "待归属签认",
                "source_docs": ["DRAFT-2026-BP007"],
                "bound_assessment_id": "BA-2026-FR007",
                "note": "今年北坡火情；先前手填地点过粗，待乙凭可信底稿更正签认。",
            },
        ],
        # 底稿/原文：签认与旧记录核实都必须引用真实来源。
        "drafts": [
            {
                "draft_id": "DRAFT-2025-BP007",
                "title": "2025北坡FR-007过火范围实测底稿",
                "year": 2025,
                "fire_uid": "FS-FR007-2025",
                "credibility": "归档可信底稿（GPS轨迹+测绘签认）",
                "location_text": "北坡西沟三道梁（E116.310, N39.872）",
                "origin_text": (
                    "2025年10月18日，北坡西沟三道梁一线发生地表火，"
                    "编号FR-007；实测过火边界 E116.305–116.318、N39.868–39.876，"
                    "底稿附GPS轨迹与测绘员签认。"
                ),
            },
            {
                "draft_id": "DRAFT-2026-BP007",
                "title": "2026北坡北沟FR-007现场可信底稿",
                "year": 2026,
                "fire_uid": None,
                "credibility": "可信底稿（GPS轨迹+现场照片编号齐全）",
                "location_text": "北坡北沟（E116.521, N40.183）",
                "origin_text": (
                    "2026年11月28日，北坡北沟（E116.521, N40.183）发现烟点，"
                    "当日过火，现场序列照片 BP07-2026-01 至 BP07-2026-12；"
                    "本底稿由乙沿GPS轨迹复核，确认即今年北坡简称 FR-007 的火点，"
                    "与2025年西沟三道梁 FR-007 不是同一火点。"
                ),
            },
            {
                "draft_id": "DRAFT-1998-BP007",
                "title": "北坡FR-007旧笔录残页（唯一来源）",
                "year": None,
                "fire_uid": None,
                "credibility": "残破单页，无年份、无第二来源",
                "location_text": "北坡（沟位字迹残缺）",
                "origin_text": (
                    "〔残页〕……北坡……FR-007……过火约……〔年份处虫蛀缺失〕……"
                    "仅有此一页笔录，无同年评估、无第二来源可互证。"
                ),
                "single_source": True,
            },
        ],
        # 过火评估档案（归属结构增强版；原通用 burn_area 模块保持不变）。
        "assessments": [
            {
                "assessment_id": "BA-2025-FR007",
                "title": "2025年北坡FR-007过火评估",
                "hand_name": "北坡FR-007",
                "record_year": 2025,
                "status": "已完成",
                "area": "11.6公顷",
                "loss": "成熟松林7.2公顷、灌木4.4公顷",
                "assessor": "赵分险",
                "assessment_date": "2025-10-25",
                "binding": {
                    "mode": "source",
                    "fire_uid": "FS-FR007-2025",
                    "candidate_id": None,
                    "revision": 0,
                    "bound_by": "seed",
                    "draft_id": "DRAFT-2025-BP007",
                    "at": SEED_AT,
                },
                "source_receipt_no": "SRC-RCP-BA2025",
                "evidence_link_nos": [],
                "manual_origin_check": False,
                "origin_verified": True,
                "note": "已明确绑定真实火情来源，按 fire_uid 定位。",
            },
            {
                "assessment_id": "BA-2026-FR007",
                "title": "2026年北坡FR-007过火评估（手填待归属）",
                "hand_name": "北坡FR-007",
                "hand_location": "北坡",
                "record_year": None,
                "status": "待归属核实",
                "area": "暂估（待照片补录后核定）",
                "loss": "待核实",
                "assessor": "赵分险",
                "assessment_date": "2026-12-04",
                "binding": {
                    "mode": "hand_name",
                    "fire_uid": None,
                    "candidate_id": "CAND-FR007-BEIPO",
                    "revision": 0,
                    "bound_by": None,
                    "draft_id": None,
                    "at": None,
                },
                "source_receipt_no": "SRC-RCP-BA2026",
                "evidence_link_nos": [],
                "manual_origin_check": False,
                "origin_verified": False,
                "note": "筛选依赖手填名称；跨年重用 FR-007 简称，必须候选定位后签认。",
            },
            {
                "assessment_id": "BA-LEGACY-FR007",
                "title": "北坡FR-007旧评估（缺火情年份）",
                "hand_name": "FR-007",
                "record_year": None,
                "status": "待原文核实",
                "area": "字迹不清",
                "loss": "字迹不清",
                "assessor": "佚名",
                "assessment_date": None,
                "binding": {
                    "mode": "unresolved",
                    "fire_uid": None,
                    "candidate_id": None,
                    "revision": 0,
                    "bound_by": None,
                    "draft_id": "DRAFT-1998-BP007",
                    "at": None,
                },
                "source_receipt_no": "SRC-RCP-LEG",
                "evidence_link_nos": [],
                "manual_origin_check": True,
                "missing_fields": ["fire_year"],
                "source_count": 1,
                "origin_doc_id": "DRAFT-1998-BP007",
                "origin_verified": False,
                "origin_check": None,
                "note": "缺年份且唯一来源；只给经办人查原文，系统不得自动取第一个同名项。",
            },
        ],
        # 候选号：手填名称归一化后的候选槽，跨年后选挂在同一个原候选号下。
        "candidates": [
            {
                "candidate_id": "CAND-FR007-BEIPO",
                "query_name": "北坡FR-007",
                "normalized_key": "FR-007@北坡",
                "assessment_id": "BA-2026-FR007",
                "status": "待归属签认",
                "association_revision": 0,
                "options": [
                    {
                        "fire_uid": "FS-FR007-2025",
                        "year": 2025,
                        "code": "FR-007",
                        "region": "北坡",
                        "match_reasons": ["简称 FR-007 相同", "林区“北坡”相同", "年份=2025"],
                    },
                    {
                        "fire_uid": "FS-FR007-2026",
                        "year": 2026,
                        "code": "FR-007",
                        "region": "北坡",
                        "match_reasons": ["简称 FR-007 相同", "林区“北坡”相同", "年份=2026（今年）"],
                    },
                ],
                "attribution": None,
            }
        ],
        # 评估来源回执：接报席据此查清哪件已办、哪些还缺归属核实。
        "source_receipts": [
            {
                "receipt_no": "SRC-RCP-BA2025",
                "assessment_id": "BA-2025-FR007",
                "fire_uid": "FS-FR007-2025",
                "year": 2025,
                "located_by": "explicit_source_binding",
                "attribution_verified": True,
                "handled": True,
                "state": "已办",
                "summary": "评估已完成，按实际火情来源 FS-FR007-2025 定位；"
                "另一年同简称记录未带入。",
                "updated_at": SEED_AT,
            },
            {
                "receipt_no": "SRC-RCP-BA2026",
                "assessment_id": "BA-2026-FR007",
                "fire_uid": None,
                "year": None,
                "located_by": "hand_filled_name",
                "attribution_verified": False,
                "handled": False,
                "state": "缺归属核实",
                "blockers": ["手填简称跨年重名（2025/2026 两个 FR-007）", "记录缺火情年份"],
                "summary": "候选结果含两个年份火点，待乙凭可信底稿签认。",
                "updated_at": SEED_AT,
            },
            {
                "receipt_no": "SRC-RCP-LEG",
                "assessment_id": "BA-LEGACY-FR007",
                "fire_uid": None,
                "year": None,
                "located_by": "legacy_single_source",
                "attribution_verified": False,
                "handled": False,
                "state": "待原文核实",
                "manual_origin_check": True,
                "missing_fields": ["fire_year"],
                "source_count": 1,
                "auto_selected": False,
                "summary": "旧记录缺年份且仅单一来源，需经办人核实原文；禁止自动取第一个同名项。",
                "updated_at": SEED_AT,
            },
        ],
        # 补录单：甲的原补录号挂在原候选号下，火点未定前 fire_uid 为空。
        "supplements": [
            {
                "supplement_no": "BL-2026-BP07-001",
                "kind": "candidate_evidence",
                "title": "甲的北坡FR-007过火照片补录（原候选号）",
                "owner_id": "JIA",
                "owner_name": "甲",
                "candidate_id": "CAND-FR007-BEIPO",
                "assessment_id": "BA-2026-FR007",
                "fire_uid": None,
                "binding_revision": 0,
                "status": "待上传",
                "expected_photo_count": 8,
                "received": [],
                "duplicate_ack_count": 0,
                "upload_session": {
                    "session_id": "UP-BL-2026-BP07-001",
                    "connected": True,
                    "last_seq": 0,
                },
                "claim": None,
                "created_at": SEED_AT,
                "updated_at": SEED_AT,
                "note": "补录号在火点未定时签发，照片先挂原候选号等待核实。",
            }
        ],
        # 接手请求：候选建档时接报席开过一个修订 0 的请求（变更前会话）。
        "handover_receipts": [],
        "handover_requests": [
            {
                "request_no": "HO-2026-0001",
                "origin": "original_candidate",
                "candidate_id": "CAND-FR007-BEIPO",
                "assessment_id": "BA-2026-FR007",
                "supplement_no": "BL-2026-BP07-001",
                "receipt_no": None,
                "opened_by": "INTAKE_BING",
                "opened_by_name": "丙",
                "opened_at": SEED_AT,
                "binding_revision": 0,
                "fire_uid": None,
                "state": "待继续",
                "session_token": "TOK-HO-SEED-0001",
                "progress": [],
                "superseded_by": None,
            }
        ],
        "evidence_links": [],
        "events": [
            {
                "seq": 1,
                "at": SEED_AT,
                "actor_id": "SYSTEM",
                "actor_role": "SYSTEM",
                "type": "scenario_seed",
                "ref": "CAND-FR007-BEIPO",
                "message": "建立北坡FR-007跨年后选：2025 与 2026 两个真实火点共用简称。",
                "detail": {},
            },
            {
                "seq": 2,
                "at": SEED_AT,
                "actor_id": "INTAKE_BING",
                "actor_role": "INTAKE",
                "type": "handover_opened",
                "ref": "HO-2026-0001",
                "message": "接报席丙从原候选打开评估补报接手请求（关联修订0）。",
                "detail": {"binding_revision": 0},
            },
            {
                "seq": 3,
                "at": SEED_AT,
                "actor_id": "SYSTEM",
                "actor_role": "SYSTEM",
                "type": "supplement_issued",
                "ref": "BL-2026-BP07-001",
                "message": "向甲签发过火照片补录号，挂原候选号，火点待定。",
                "detail": {"owner_id": "JIA", "candidate_id": "CAND-FR007-BEIPO"},
            },
        ],
    }


def fresh_doc() -> dict[str, Any]:
    """深拷贝基线，避免调用方意外共享可变种子。"""
    return deepcopy(build_fr007_doc())
