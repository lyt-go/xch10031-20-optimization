#!/usr/bin/env python3
"""FR-007 跨年重名情景端到端验收脚本。

按任务叙述的协议逐步操作真实 HTTP 接口（自带临时 SQLite + 线程内 uvicorn，
也可用环境变量 ``FR007_BASE_URL`` 指向已启动的后端）：

  1. 候选定位：北坡两年 FR-007 只给候选、绝不自动取首项；
     已显式绑定的评估按 fire_uid 定位，另一年同简称不带入；旧记录走原文核实；
  2. 甲在 2025/2026 两个年份上下文打开同一原候选待核记录，用原补录号上传一半照片；
  3. 乙凭可信底稿做独立的归属签认，确认 2026 年火点（修订 0→1）；
  4. 变更前打开的陈旧接手请求继续写入被 409 拦截，且不落任何改动；
  5. 路径A：接报席丙凭接手凭条从原候选重新打开接手请求并继续；
     甲（现场角色）被 403 拒绝；
  6. 路径B：甲从新火情 F26 发起全新空补报单，旧照片不静默流入；
  7. 认领授权矩阵：丁无权认领（403）；甲认领到 2025 目标被拒（409 串年）；
     甲显式认领 F26 成功并建立可审计引用；重复认领幂等；接报席凭条援引确认；
  8. 提交接手；随后断开上传、断连期间片段被拒、恢复原补录号、重放同一批片段，
     待核箱核对每张照片只接收一次；
  9. 来源回执板核对“已办 / 缺归属核实 / 已核实待判定”。

运行：
    cd backend && .venv/bin/python scripts/verify_fr007_scenario.py
退出码 0 表示全部检查通过。报告写到 scripts/FR007_VERIFICATION_REPORT.md。
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# ---- 必须在导入 app.store 之前指定独立临时库，保证验收可重复、不污染开发库 ----
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_TMP_DIR = tempfile.mkdtemp(prefix="fr007-verify-")
os.environ.setdefault("WORKBENCH_DB", str(Path(_TMP_DIR) / "fr007_verify.sqlite3"))
sys.path.insert(0, str(_BACKEND_DIR))

# ---------------------------------------------------------------- 测试身份
JIA = ("JIA", "FIELD")            # 甲：原补录号持有人、现场上传人
YI = ("YI", "ASSESSOR")          # 乙：评估分析师，归属签认人
BING = ("INTAKE_BING", "INTAKE")  # 丙：接报席
DING = ("DING", "FIELD")         # 丁：其他巡护员（无关第三方）

CAND = "CAND-FR007-BEIPO"
F25 = "FS-FR007-2025"
F26 = "FS-FR007-2026"
BA25 = "BA-2025-FR007"
BA26 = "BA-2026-FR007"
BLEG = "BA-LEGACY-FR007"
BLJ = "BL-2026-BP07-001"
HO_SEED = "HO-2026-0001"
TOK_SEED = "TOK-HO-SEED-0001"
DRAFT26 = "DRAFT-2026-BP007"
CORRECT_LOC_2026 = "北坡北沟（E116.521, N40.183）"


class Report:
    def __init__(self) -> None:
        self.checks: list[tuple[str, str, bool, str]] = []
        self.group = ""

    def group_title(self, title: str) -> None:
        self.group = title
        print(f"\n===== {title} =====")

    def check(self, name: str, cond: bool, evidence: str = "") -> bool:
        self.checks.append((self.group, name, bool(cond), evidence))
        mark = "PASS" if cond else "FAIL"
        print(f"[{mark}] {name}" + (f"  —— {evidence}" if evidence else ""))
        return bool(cond)

    def summary(self) -> tuple[int, int]:
        passed = sum(1 for _, _, ok, _ in self.checks if ok)
        return passed, len(self.checks) - passed


R = Report()


# ---------------------------------------------------------------- HTTP 客户端
def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


BASE_URL = os.environ.get("FR007_BASE_URL", "").rstrip("/")
_server_thread: threading.Thread | None = None


def start_server_if_needed() -> None:
    global BASE_URL, _server_thread
    if BASE_URL:
        print(f"使用外部后端：{BASE_URL}")
        return
    import uvicorn
    from app.main import app

    port = _free_port()
    BASE_URL = f"http://127.0.0.1:{port}"
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    _server_thread = threading.Thread(target=server.run, name="fr007-uvicorn", daemon=True)
    _server_thread.start()
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            status, _ = call("GET", "/api/health")
            if status == 200:
                print(f"线程内后端已就绪：{BASE_URL}（临时库 {os.environ['WORKBENCH_DB']}）")
                return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("验收后端启动超时")


def call(method: str, path: str, actor: tuple[str, str] | None = None, body: dict | None = None):
    """发起 HTTP 调用，返回 (status_code, json_body)。

    本系统的 POST 动作接口都声明了 JSON body 模型（与通用资源路由一致），
    因此 POST 且未显式给体时补发 ``{}``；身份仍走 X-Actor-* 头。
    """
    url = f"{BASE_URL}/api/burn-attribution{path}" if not path.startswith("/api/") else f"{BASE_URL}{path}"
    data = None
    headers = {"Accept": "application/json"}
    if body is None and method.upper() == "POST":
        body = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if actor is not None:
        headers["X-Actor-Id"] = actor[0]
        headers["X-Actor-Role"] = actor[1]
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return exc.code, payload


def expect_error(name: str, method: str, path: str, actor, body: dict | None, code: str, status: int) -> dict:
    got_status, data = call(method, path, actor, body)
    ok = got_status == status and data.get("code") == code
    R.check(name, ok, f"HTTP {got_status} code={data.get('code')}（期望 {status}/{code}） msg={data.get('message','')[:80]}")
    return data


def photo_payload(i: int) -> dict:
    content = f"FR007-2026-BEIPO-PHOTO-{i:02d}".encode("utf-8")
    return {
        "photo_id": f"PH-JIA-{i:02d}",
        "seq": i,
        "filename": f"BP07-2026-{i:02d}.jpg",
        "sha256": hashlib.sha256(content).hexdigest(),
        "size": len(content),
        "idempotency_key": f"{BLJ}:PH-JIA-{i:02d}",
    }


# ---------------------------------------------------------------- 情景执行
def run() -> int:
    start_server_if_needed()

    # G0 复位与基线 -------------------------------------------------------
    R.group_title("G0 情景基线与复位")
    status, data = call("POST", "/reset")
    R.check("重置 FR-007 情景成功", status == 200 and data.get("ok") is True, f"HTTP {status}")

    status, data = call("GET", "/fire-sources")
    sources = {s["fire_uid"]: s for s in data["items"]}
    R.check("存在两个年份的北坡 FR-007 稳定来源",
            F25 in sources and F26 in sources
            and sources[F25]["code"] == "FR-007" and sources[F25]["year"] == 2025
            and sources[F26]["code"] == "FR-007" and sources[F26]["year"] == 2026,
            f"{F25}=2025 / {F26}=2026，uid 不同")

    # G1 候选定位 ---------------------------------------------------------
    R.group_title("G1 候选定位：跨年重名只出候选，绝不自动取首项")
    status, data = call("GET", "/candidates?name=" + urllib.parse.quote("北坡FR-007"))
    uids = [c["fire_uid"] for c in data.get("candidates", [])]
    R.check("手填“北坡FR-007”解析为跨年歧义候选（2025+2026）",
            status == 200 and data.get("mode") == "cross_year_ambiguous" and set(uids) == {F25, F26},
            f"mode={data.get('mode')} candidates={uids}")
    R.check("候选接口永不自动选定", data.get("auto_select") is False and data.get("selection_required") is True,
            f"auto_select={data.get('auto_select')}")
    R.check("给出跨年重名警告", any("多个年份" in w for w in data.get("warnings", [])), str(data.get("warnings"))[:160])

    status, data2 = call("GET", "/candidates?code=FR-007")
    R.check("仅按简称 FR-007 检索同样命中两个年份",
             {c["fire_uid"] for c in data2.get("candidates", [])} == {F25, F26})

    status, data = call("GET", f"/fire-sources/{F25}/assessments")
    R.check("2025 来源只定位到已显式绑定的 BA-2025",
            [a["assessment_id"] for a in data["items"]] == [BA25], str([a["assessment_id"] for a in data["items"]]))
    status, data = call("GET", f"/fire-sources/{F26}/assessments")
    R.check("签认前 2026 来源下没有绑定评估（手填记录不按简称串入）",
            data["items"] == [], str([a["assessment_id"] for a in data["items"]]))
    status, data = call("GET", f"/assessments?fire_uid={F25}")
    R.check("评估按 fire_uid 过滤：F25 仅 BA-2025", [a["assessment_id"] for a in data["items"]] == [BA25])

    status, data = call("GET", "/candidates?name=FR-007")
    manual = {m["assessment_id"]: m for m in data.get("manual_verify", [])}
    R.check("缺年份/单一来源旧记录进入原文核实队列且 auto_selected=False",
            BLEG in manual and manual[BLEG]["auto_selected"] is False
            and manual[BLEG]["requires_manual_origin_check"] is True,
            str(manual.get(BLEG, {}))[:160])
    status, data = call("GET", f"/assessments/{BLEG}")
    R.check("旧评估仍无 fire_uid 绑定", data["binding"]["fire_uid"] is None and data["manual_origin_check"] is True)
    status, data = call("GET", f"/assessments/{BLEG}/origin-text")
    R.check("经办人可调取旧记录原文（残页）",
            status == 200 and data.get("origin_text") and "FR-007" in data["origin_text"] and "残页" in data["origin_text"])
    status, data = call("POST", f"/assessments/{BLEG}/origin-check", BING,
                        {"result": "confirmed_year", "note": "骑缝章可辨 1998 年，经办人核对原文。"})
    R.check("经办人登记原文核实结论后仍不自动绑定",
            status == 200 and data["assessment"]["origin_verified"] is True
            and data["assessment"]["binding"]["fire_uid"] is None
            and data["source_receipt"]["state"] == "原文已核实·待人工归属判定",
            f"receipt={data.get('source_receipt', {}).get('state')}")

    # G2 甲打开两个年份上下文，用原补录号上传一半 ---------------------------
    R.group_title("G2 甲在两个年份 FR-007 中打开待核记录，原补录号上传一半照片")
    status, open25 = call("POST", f"/candidates/{CAND}/open-pending", JIA, {"preferred_fire_uid": F25})
    status2, open26 = call("POST", f"/candidates/{CAND}/open-pending", JIA, {"preferred_fire_uid": F26})
    b25 = open25.get("supplement", {})
    b26 = open26.get("supplement", {})
    R.check("2025 上下文打开待核记录，解析到原补录号",
            status == 200 and b25.get("supplement_no") == BLJ and b25.get("candidate_id") == CAND,
            f"supplement={b25.get('supplement_no')}")
    R.check("2026 上下文打开同一待核记录，仍是同一个原候选号/原补录号",
            status2 == 200 and b26.get("supplement_no") == BLJ
            and b26.get("candidate_id") == CAND and b25.get("supplement_no") == b26.get("supplement_no"),
            "两个年份入口共用一张补录号")
    R.check("火点未定前补录单 fire_uid 为空（照片挂原候选号）",
            b25.get("fire_uid") is None and b26.get("fire_uid") is None
            and "待归属核实" in b25.get("attribution_state", ""), b25.get("attribution_state", ""))

    receipt_nos = []
    upload_ok = True
    for i in range(1, 5):  # 一半 = 4/8
        st, up = call("POST", f"/supplements/{BLJ}/photos", JIA, photo_payload(i))
        if not (st == 200 and up.get("duplicate") is False and up.get("receipt_no")):
            upload_ok = False
            print("   上传失败:", i, st, up)
        receipt_nos.append(up.get("receipt_no"))
    R.check("甲通过原补录号上传前 4 张（一半）照片，逐张出回执", upload_ok and len(set(receipt_nos)) == 4,
            f"receipts={receipt_nos}")

    st, bl = call("GET", f"/supplements/{BLJ}")
    R.check("补录单累计 4 张、照片号唯一、仍未绑定火情",
            bl["photo_count"] == 4 and bl["unique_photo_count"] == 4 and bl["fire_uid"] is None,
            f"count={bl['photo_count']} fire_uid={bl['fire_uid']} status={bl['status']}")
    st, box = call("GET", "/pending-box")
    box_item = next((s for s in box["photo_supplements"] if s["supplement_no"] == BLJ), None)
    R.check("待核箱可见原补录及其 4 张待核实照片",
            box_item is not None and box_item["photo_count"] == 4 and box_item["unique_photo_count"] == 4
            and all(p.get("receipt_count") == 1 for p in box_item["received"]),
            f"box summary={box['summary']}")
    st, links = call("GET", "/evidence-links")
    R.check("归属未签认前没有任何证据认领链接", links["items"] == [])
    st, s25 = call("GET", f"/fire-sources/{F25}")
    st, s26 = call("GET", f"/fire-sources/{F26}")
    R.check("两个火情来源的证据照片数均为 0（照片尚未归属）",
            s25["evidence_photo_count"] == 0 and s26["evidence_photo_count"] == 0)

    # G3 乙签认 -----------------------------------------------------------
    R.group_title("G3 乙凭可信底稿更正手填地点，签认今年（2026）火点")
    st, sign = call("POST", f"/candidates/{CAND}/sign-off", YI, {
        "fire_uid": F26, "draft_id": DRAFT26,
        "corrected_location": CORRECT_LOC_2026, "expected_revision": 0,
        "note": "可信底稿GPS轨迹与照片编号互证，确认今年北坡北沟火点。",
    })
    R.check("乙签认成功，候选修订 0→1 并归属 F26",
            st == 200 and sign.get("candidate", {}).get("association_revision") == 1
            and sign.get("attribution", {}).get("fire_uid") == F26,
            f"HTTP {st} rev={sign.get('candidate', {}).get('association_revision')}")
    R.check("评估按签认结果绑定 2026 真实来源，位置被更正",
            sign.get("assessment", {}).get("binding", {}).get("fire_uid") == F26
            and sign.get("assessment", {}).get("binding", {}).get("mode") == "attributed_source"
            and sign.get("fire_source", {}).get("precise_location") == CORRECT_LOC_2026,
            sign.get("fire_source", {}).get("precise_location", ""))
    st, sign_again = call("POST", f"/candidates/{CAND}/sign-off", YI,
                          {"fire_uid": F26, "draft_id": DRAFT26})
    R.check("同一归属重复签认幂等（不产生新修订）",
            st == 200 and sign_again.get("already_attributed") is True
            and sign_again.get("candidate", {}).get("association_revision") == 1)
    expect_error("已签认后试图改签 2025 同简称火点被拒",
                 "POST", f"/candidates/{CAND}/sign-off", YI,
                 {"fire_uid": F25, "draft_id": "DRAFT-2025-BP007", "expected_revision": 1},
                 "ALREADY_ATTRIBUTED", 409)

    st, bl_after = call("GET", f"/supplements/{BLJ}")
    R.check("签认动作不触碰照片：仍是 4 张、fire_uid 为空、无认领",
            bl_after["photo_count"] == 4 and bl_after["fire_uid"] is None and bl_after.get("claim") is None,
            "证据补录与归属签认确为两个独立动作")
    st, ev = call("GET", "/events")
    types = {e["type"] for e in ev["items"]}
    sign_event = next((e for e in ev["items"] if e["type"] == "attribution_signoff"), None)
    R.check("审计日志同时保留照片接收与归属签认两类独立事件",
            "photo_received" in types and "attribution_signoff" in types
            and sign_event and sign_event["detail"].get("photo_action", "").startswith("未触发"),
            f"event types={sorted(types)}")

    st, receipts = call("GET", "/source-receipts")
    rmap = {r["receipt_no"]: r for r in receipts["items"]}
    R.check("来源回执板：2025 件=已办；2026 件=归属已核实待接办；旧件=原文已核实待判定",
            rmap["SRC-RCP-BA2025"]["state"] == "已办" and rmap["SRC-RCP-BA2025"]["handled"] is True
            and rmap["SRC-RCP-BA2026"]["state"] == "归属已核实·待接办补报"
            and rmap["SRC-RCP-BA2026"]["fire_uid"] == F26
            and rmap["SRC-RCP-LEG"]["state"] == "原文已核实·待人工归属判定",
            f"2025={rmap['SRC-RCP-BA2025']['state']} / 2026={rmap['SRC-RCP-BA2026']['state']} / LEG={rmap['SRC-RCP-LEG']['state']}")
    st, f26a = call("GET", f"/fire-sources/{F26}/assessments")
    st, f25a = call("GET", f"/fire-sources/{F25}/assessments")
    R.check("签认后按来源定位：F26 带出 BA-2026，F25 仍只有 BA-2025（跨年记录不互相带入）",
            [a["assessment_id"] for a in f26a["items"]] == [BA26]
            and [a["assessment_id"] for a in f25a["items"]] == [BA25])

    # G4 陈旧接手请求防护 --------------------------------------------------
    R.group_title("G4 关联变更后，变更前的接手会话不能静默写入另一火情")
    expect_error("变更前修订0的种子接手请求继续办理 → 409 ASSOCIATION_CHANGED",
                 "POST", f"/handover-requests/{HO_SEED}/advance", BING,
                 {"step": "continue", "session_token": TOK_SEED},
                 "ASSOCIATION_CHANGED", 409)
    st, state = call("GET", "/state")
    ho_seed = next(h for h in state["handover_requests"] if h["request_no"] == HO_SEED)
    ba26_now = next(a for a in state["assessments"] if a["assessment_id"] == BA26)
    rc26 = next(r for r in state["source_receipts"] if r["receipt_no"] == "SRC-RCP-BA2026")
    R.check("被拒写入后旧请求/评估/回执均保持原状（无静默改写）",
            ho_seed["state"] == "待继续" and ba26_now["status"] == "归属已确认"
            and rc26["state"] == "归属已核实·待接办补报",
            f"ho={ho_seed['state']} ba={ba26_now['status']} receipt={rc26['state']}")

    # G5 路径A -------------------------------------------------------------
    R.group_title("G5 路径A：接报席凭接手凭条从原候选重新打开接手请求")
    st, hr = call("POST", f"/assessments/{BA26}/handover-receipts", BING)
    hr_no = hr.get("receipt", {}).get("receipt_no")
    R.check("接报席丙就候选结果领取评估补报接手凭条（修订1/目标F26）",
            st == 200 and hr_no and hr["receipt"]["fire_uid"] == F26
            and hr["receipt"]["association_revision"] == 1 and hr["receipt"]["holder_id"] == "INTAKE_BING"
            and "reopen_original_candidate_handover" in hr["receipt"]["permissions"],
            f"receipt={hr_no}")
    expect_error("现场角色甲不能签发接报席接手凭条 → 403",
                 "POST", f"/assessments/{BA26}/handover-receipts", JIA, {},
                 "FORBIDDEN_ROLE", 403)
    st, reopen = call("POST", f"/candidates/{CAND}/reopen-handover", BING, {"receipt_no": hr_no})
    ho_new = reopen.get("request", {})
    ho_new_no = ho_new.get("request_no")
    ho_new_tok = ho_new.get("session_token")
    R.check("丙凭条从原候选重新打开接手请求，绑定当前修订1与 F26，沿用原补录号",
            st == 200 and ho_new_no and ho_new["binding_revision"] == 1 and ho_new["fire_uid"] == F26
            and ho_new["supplement_no"] == BLJ and ho_new["origin"] == "original_candidate",
            f"new request={ho_new_no} token={'有' if ho_new_tok else '无'}")
    expect_error("甲持同一凭条不能为接报席重新打开接手请求 → 403",
                 "POST", f"/candidates/{CAND}/reopen-handover", JIA, {"receipt_no": hr_no},
                 "FORBIDDEN_ROLE", 403)
    st, adv = call("POST", f"/handover-requests/{ho_new_no}/advance", BING,
                   {"step": "continue", "session_token": ho_new_tok, "note": "接报席继续补报"})
    R.check("丙在新接手请求上继续办理成功（请求=办理中，评估=补报办理中）",
            st == 200 and adv["request"]["state"] == "办理中"
            and adv["assessment"]["status"] == "补报办理中"
            and adv["source_receipt"]["state"] == "接办补报中",
            f"request={adv.get('request', {}).get('state')}")
    expect_error("甲尝试继续丙的接手请求 → 403（身份无权，现场上传权不替代接报席接手权）",
                 "POST", f"/handover-requests/{ho_new_no}/advance", JIA,
                 {"step": "continue", "session_token": ho_new_tok},
                 "FORBIDDEN_ROLE", 403)
    expect_error("会话令牌错误 → 403 SESSION_TOKEN_INVALID",
                 "POST", f"/handover-requests/{ho_new_no}/advance", BING,
                 {"step": "continue", "session_token": "WRONG-TOKEN"},
                 "SESSION_TOKEN_INVALID", 403)
    st, state = call("GET", "/state")
    ho_seed2 = next(h for h in state["handover_requests"] if h["request_no"] == HO_SEED)
    R.check("旧请求被新请求取代并留下 superseded_by 审计链",
            ho_seed2["state"] == "已被重新打开取代" and ho_seed2.get("superseded_by") == ho_new_no,
            f"{HO_SEED} -> {ho_seed2.get('superseded_by')}")

    # G6 路径B -------------------------------------------------------------
    R.group_title("G6 路径B：从新火情 F26 发起现场补报，检查照片是否流入另一案件")
    st, nsup = call("POST", f"/fire-sources/{F26}/supplements", JIA,
                    {"note": "乙签认后，甲从今年新火情发起现场补报"})
    bl_new = nsup.get("supplement", {}).get("supplement_no")
    R.check("甲从已确认的 2026 新火情发起全新现场补报单（空单）",
            st == 200 and bl_new and nsup["supplement"]["fire_uid"] == F26
            and nsup["supplement"]["kind"] == "fire_field" and nsup["supplement"]["photo_count"] == 0,
            f"new supplement={bl_new}")
    st, anon = call("POST", f"/fire-sources/{F26}/supplements", None, {})
    R.check("匿名身份不能发起火情补报 → 403", st == 403 and anon.get("code") == "FORBIDDEN_ROLE",
            f"HTTP {st} code={anon.get('code')}")
    st, links = call("GET", "/evidence-links")
    st, blnew_view = call("GET", f"/supplements/{bl_new}")
    R.check("新火情补报单初始无照片，原候选的 4 张照片未静默流入",
            blnew_view["photo_count"] == 0 and links["items"] == [],
            f"BL-NEW photos={blnew_view['photo_count']} links={len(links['items'])}")
    st, f25 = call("GET", f"/fire-sources/{F25}")
    R.check("2025 另一案件始终没有任何照片/链接流入", f25["evidence_photo_count"] == 0 and f25["evidence_link_count"] == 0)

    # G7 认领矩阵 ----------------------------------------------------------
    R.group_title("G7 归属确认后：谁可以把先提交照片据为补报证据")
    expect_error("无关第三方丁认领甲的照片 → 403 CLAIM_FORBIDDEN",
                 "POST", f"/supplements/{BLJ}/claim-evidence", DING, {"fire_uid": F26},
                 "CLAIM_FORBIDDEN", 403)
    expect_error("甲把原候选照片认领到 2025 另一年同简称火点 → 409 CLAIM_TARGET_MISMATCH",
                 "POST", f"/supplements/{BLJ}/claim-evidence", JIA, {"fire_uid": F25},
                 "CLAIM_TARGET_MISMATCH", 409)
    st, links = call("GET", "/evidence-links")
    st, f25 = call("GET", f"/fire-sources/{F25}")
    st, f26 = call("GET", f"/fire-sources/{F26}")
    R.check("两次失败认领均未产生链接/照片归属",
            links["items"] == [] and f25["evidence_photo_count"] == 0 and f26["evidence_photo_count"] == 0)

    st, claim = call("POST", f"/supplements/{BLJ}/claim-evidence", JIA, {"fire_uid": F26})
    el1 = claim.get("link", {}).get("link_no")
    R.check("原上传人甲显式认领 4 张先提交照片为 F26 证据（owner_claim）",
            st == 200 and claim.get("already_claimed") is False and el1
            and claim["link"]["mode"] == "owner_claim"
            and claim["link"]["photo_ids"] == [f"PH-JIA-0{i}" for i in range(1, 5)]
            and claim["link"]["fire_uid"] == F26,
            f"link={el1} photos={claim.get('link', {}).get('photo_ids')}")
    st, f26 = call("GET", f"/fire-sources/{F26}")
    st, f25 = call("GET", f"/fire-sources/{F25}")
    R.check("认领后 F26 案件引用 4 张照片，F25 仍为 0（不串案）",
            f26["evidence_photo_count"] == 4 and el1 in f26["evidence_link_nos"]
            and f25["evidence_photo_count"] == 0,
            f"F26 count={f26['evidence_photo_count']} F25 count={f25['evidence_photo_count']}")
    st, blj = call("GET", f"/supplements/{BLJ}")
    R.check("认领只建引用不复制：原补录号仍是 4 张存储、claim 指向链接",
            blj["photo_count"] == 4 and blj["unique_photo_count"] == 4 and blj["claim"]["link_no"] == el1)
    st, ba26v = call("GET", f"/assessments/{BA26}")
    st, ba25v = call("GET", f"/assessments/{BA25}")
    R.check("证据链接只挂到 2026 评估，2025 评估无链接",
            ba26v["evidence_link_nos"] == [el1] and ba25v["evidence_link_nos"] == [])
    st, claim2 = call("POST", f"/supplements/{BLJ}/claim-evidence", JIA, {"fire_uid": F26})
    R.check("重复认领幂等：同一链接、不重复建链",
            st == 200 and claim2.get("already_claimed") is True and claim2["link"]["link_no"] == el1)
    st, links = call("GET", "/evidence-links")
    R.check("全局证据链接仍只有 1 条", len(links["items"]) == 1)

    st, adopt = call("POST", f"/handover-requests/{ho_new_no}/adopt-evidence", BING,
                    {"session_token": ho_new_tok})
    R.check("接报席丙在接手请求下凭条援引同一批照片（desk_adopt 确认，不新增链接）",
            st == 200 and adopt.get("link", {}).get("link_no") == el1 and adopt.get("adoption_recorded") is True,
            f"link={adopt.get('link', {}).get('link_no')} recorded={adopt.get('adoption_recorded')}")
    st, submit = call("POST", f"/handover-requests/{ho_new_no}/advance", BING,
                     {"step": "submit", "session_token": ho_new_tok, "note": "证据齐备，提交补报"})
    R.check("证据认领后接报席可提交补报，来源回执转为已提交",
            st == 200 and submit["request"]["state"] == "已提交"
            and submit["source_receipt"]["state"] == "补报已提交（证据已认领）",
            submit.get("source_receipt", {}).get("state", ""))

    # G8 断连 / 恢复 / 恰好一次 --------------------------------------------
    R.group_title("G8 断开上传并恢复原补录，待核箱核对照片只接收一次")
    st, disc = call("POST", f"/supplements/{BLJ}/disconnect", JIA)
    R.check("甲断开上传通道（原补录与已收照片保留）",
            st == 200 and disc["supplement"]["status"] == "上传中断"
            and disc["supplement"]["upload_session"]["connected"] is False
            and disc["supplement"]["photo_count"] == 4)
    st, box = call("GET", "/pending-box")
    box_item = next((s for s in box["photo_supplements"] if s["supplement_no"] == BLJ), None)
    R.check("断开后待核箱仍能核对到原补录的 4 张照片（持久化）",
            box_item is not None and box_item["photo_count"] == 4)
    st, replay_broken = call("POST", f"/supplements/{BLJ}/photos", JIA, photo_payload(1))
    R.check("断连期间重发片段被拒绝（UPLOAD_SESSION_DISCONNECTED），不产生接收",
            st == 409 and replay_broken.get("code") == "UPLOAD_SESSION_DISCONNECTED",
            f"HTTP {st} code={replay_broken.get('code')}")
    st, restored = call("POST", f"/supplements/{BLJ}/restore", JIA)
    R.check("恢复原补录：沿用同一补录号、同一批照片，不新建补录单",
            st == 200 and restored["supplement"]["supplement_no"] == BLJ
            and restored["supplement"].get("same_record") is True
            and restored["supplement"]["photo_count"] == 4
            and restored["supplement"]["upload_session"]["connected"] is True,
            f"same={restored.get('supplement', {}).get('same_record')} count={restored.get('supplement', {}).get('photo_count')}")

    replay_results = []
    for i in range(1, 5):
        st, rep = call("POST", f"/supplements/{BLJ}/photos", JIA, photo_payload(i))
        replay_results.append((i, st, rep))
    R.check("恢复后重放同一批 4 个片段全部按幂等键识别为重复回执",
            all(st == 200 and rep.get("duplicate") is True for _, st, rep in replay_results)
            and all(rep.get("receipt_no") == next(p["receipt_no"] for p in blj["received"] if p["photo_id"] == f"PH-JIA-{i:02d}")
                    for i, _, rep in replay_results),
            "重放回执号与首次回执一致")

    st, bl_final = call("GET", f"/supplements/{BLJ}")
    receipt_numbers = [p["receipt_no"] for p in bl_final["received"]]
    R.check("待核箱核对：原补录下照片恰好 4 张、每片一条存储回执、无重复",
            bl_final["photo_count"] == 4 and bl_final["unique_photo_count"] == 4
            and bl_final["stored_receipt_count"] == 4 and len(set(receipt_numbers)) == 4
            and all(p["receipt_count"] == 1 for p in bl_final["received"])
            and bl_final["duplicate_ack_count"] >= 4,
            f"photos={bl_final['photo_ids']} receipts={receipt_numbers} dup_acks={bl_final['duplicate_ack_count']}")
    st, box = call("GET", "/pending-box")
    box_item = next((s for s in box["photo_supplements"] if s["supplement_no"] == BLJ), None)
    R.check("待核箱视图同样显示唯一照片数=4、存储回执数=4",
            box_item["unique_photo_count"] == 4 and box_item["stored_receipt_count"] == 4)

    st, links = call("GET", "/evidence-links")
    st, f25 = call("GET", f"/fire-sources/{F25}")
    st, f26 = call("GET", f"/fire-sources/{F26}")
    st, blnew_final = call("GET", f"/supplements/{bl_new}")
    R.check("最终全局核对：仅 1 条证据链接含 4 片；F26=4、F25=0；路径B新单仍为空",
            len(links["items"]) == 1 and len(links["items"][0]["photo_ids"]) == 4
            and f26["evidence_photo_count"] == 4 and f25["evidence_photo_count"] == 0
            and blnew_final["photo_count"] == 0,
            f"links={len(links['items'])} F26={f26['evidence_photo_count']} F25={f25['evidence_photo_count']} BLNEW={blnew_final['photo_count']}")

    # G9 回执板终态 --------------------------------------------------------
    R.group_title("G9 评估来源回执终态：哪件已办、哪些还缺归属核实")
    st, receipts = call("GET", "/source-receipts")
    rmap = {r["receipt_no"]: r for r in receipts["items"]}
    R.check("2025 旧 FR-007 评估保持“已办”，未被今年流程改动",
            rmap["SRC-RCP-BA2025"]["state"] == "已办" and rmap["SRC-RCP-BA2025"]["fire_uid"] == F25)
    R.check("2026 评估回执走到“补报已提交（证据已认领）”，归属核实闭环",
            rmap["SRC-RCP-BA2026"]["state"] == "补报已提交（证据已认领）"
            and rmap["SRC-RCP-BA2026"]["fire_uid"] == F26)
    R.check("缺年份旧记录仍停在人工归属判定（系统从未自动取首项）",
            rmap["SRC-RCP-LEG"]["fire_uid"] is None and "原文已核实" in rmap["SRC-RCP-LEG"]["state"])

    return write_report()


def write_report() -> int:
    passed, failed = R.summary()
    lines = [
        "# FR-007 跨年重名 · 过火评估归属定位与接手补报 验收报告",
        "",
        f"运行时间：{time.strftime('%Y-%m-%d %H:%M:%S')}　后端：`{BASE_URL}`",
        f"结果：**{passed} 通过 / {failed} 失败 / 共 {passed + failed} 项**",
        "",
        "## 检查明细",
        "",
        "| 分组 | 检查项 | 结果 | 证据 |",
        "| --- | --- | --- | --- |",
    ]
    for group, name, ok, evidence in R.checks:
        ev = (evidence or "").replace("|", "\\|").replace("\n", " ")[:220]
        lines.append(f"| {group} | {name} | {'✅ PASS' if ok else '❌ FAIL'} | {ev} |")
    lines += [
        "",
        "## 需求条款覆盖",
        "",
        "- 跨年简称 FR-007 命中不同火点 → G1 候选歧义定位、按 fire_uid 来源定位（G1/G3）。",
        "- 已绑定评估按实际火情来源定位，另一年同简称不带入 → G1/G3/G6 的 F25/F26 断言。",
        "- 缺年份/唯一来源旧记录给经办人查原文、禁止自动取首项 → G1 原文调取与核实后仍不绑定。",
        "- 现场证据补录与归属签认分离 → G2 上传不改变归属、G3 签认不触碰照片与补录。",
        "- 无真实火点时照片挂原候选号待核实 → G2/G8 全程 supplement.fire_uid 为空。",
        "- 归属后明确谁可把先提交照片据为补报证据 → G7 甲（原上传人）与持凭条接报席可认领；丁被拒；串年目标被拒。",
        "- 不能用晚到片段为别的火点默默办结 → G7 CLAIM_TARGET_MISMATCH + 链接只引用不移动 + F25 计数恒 0。",
        "- 接报席凭候选结果拿接手凭条、凭来源回执查清已办/缺核实 → G3/G5/G9 回执板与凭条。",
        "- 补报开始后他人变更关联不得静默改写 → G4 陈旧请求 409 且零写入；G5 重新打开绑定修订1。",
        "- 两路径权限与照片流向 → G5 路径A 仅接报席；G6 路径B 空新单；G7/G8 照片不流入另一案件。",
        "- 断开上传、恢复原补录、待核箱核对只接收一次 → G8 断连拒绝、同号恢复、重放幂等、4 片各一回执。",
        "",
    ]
    report_path = _BACKEND_DIR / "scripts" / "FR007_VERIFICATION_REPORT.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n报告已写入：{report_path}")
    print(f"\n========== 验收结果：{passed} PASS / {failed} FAIL ==========")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    try:
        exit_code = run()
    except Exception as exc:  # noqa: BLE001 - 验收脚本需要把任何异常变成非零退出
        import traceback
        traceback.print_exc()
        print(f"验收脚本异常：{exc}")
        exit_code = 2
    sys.exit(exit_code)
