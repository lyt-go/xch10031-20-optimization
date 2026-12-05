# 林火防控指挥调度系统

瞭望员、巡护队员和指挥长共同管理森林火险监测预警和扑救调度，记录火情信息和队伍部署，核验火险等级后发布禁火令并启动扑救响应。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/BurnAttributionView.vue 过火归属补报专席
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装（含 burn-attribution.ts）
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/burn_attribution.py  过火归属补报专用路由
│   ├── app/burn_attribution/    候选定位/签认/凭条/认领/幂等领域服务与FR-007基线
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   ├── app/store.py          SQLite 持久化仓库与示例数据
│   └── scripts/verify_fr007_scenario.py  FR-007 情景 65 项端到端验收
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 瞭望塔登记 | `watchtower_reg` | 塔台档案 | 塔台编号、所在林区、经纬坐标 |
| 火险等级 | `fire_risk` | 等级评估 | 评估区域、气象因素、植被干燥度 |
| 巡护队伍 | `patrol_team` | 队伍档案 | 队伍编号、所属林区、队伍人数 |
| 值守记录 | `duty_watch` | 值班日志 | 值班人员、值守塔台、班次时段 |
| 火情报告 | `fire_report` | 火情档案 | 发现时间、火点位置、火势描述 |
| 扑救调度 | `dispatch_order` | 调度指令 | 关联火情、调度队伍、调度人数 |
| 隔离带开设 | `fireline_build` | 开设记录 | 关联火情、开设位置、隔离带宽度 |
| 装备使用 | `equipment_use` | 装备档案 | 装备名称、装备类型、存放地点 |
| 航空巡护 | `aerial_patrol` | 飞行任务 | 任务编号、巡护区域、飞行路线 |
| 禁火令发布 | `fireban_issue` | 禁火令 | 令号、发布区域、禁止行为 |
| 培训演练 | `training_exercise` | 演练记录 | 演练名称、演练类型、参与单位 |
| 气象站监测 | `weather_station` | 气象数据 | 监测站点、气温、风速 |
| 过火评估 | `burn_area` | 评估档案 | 关联火情、过火面积、林木损失 |
| 灾后恢复 | `rehab_plan` | 恢复方案 | 关联火情、恢复区域、恢复措施 |
| 宣传行动 | `propaganda_camp` | 宣传活动 | 活动主题、宣传方式、覆盖村组 |
| 违规记录 | `violate_record` | 查处档案 | 违规行为、违规地点、违规人员 |
| 志愿者队伍 | `volunteer_team` | 志愿档案 | 队伍名称、负责人、队伍人数 |
| 经费支出 | `fund_expend` | 经费台账 | 支出项目、资金来源、预算金额 |

## 过火评估归属定位与接手补报专席（FR-007 跨年重名情景）

针对“过火评估筛选依赖关联火情的手填名称、跨年重用简称会命中不同火点”的问题，
在通用 18 模块之外新增了一套独立领域子系统，前端入口为导航栏
**「过火归属补报专席」**（路由 `/burn-attribution`，也可从「过火评估」页右上角进入），
后端路由前缀 `/api/burn-attribution`，领域逻辑全部在
`backend/app/burn_attribution/`（`fixture.py` 情景基线、`service.py` 状态与权限、
`errors.py` 领域错误），路由在 `backend/app/routers/burn_attribution.py`，
情景数据以单文档聚合形式保存在 SQLite `modules` 表的内部键
`burn_attribution_workflow`（不进通用概览的 18 模块计数）。

情景基线：2025 与 2026 两年北坡火情共用简称 `FR-007`，各有稳定来源标识
`FS-FR007-2025` / `FS-FR007-2026`；2025 评估 `BA-2025-FR007` 已按真实来源绑定并办结；
2026 评估 `BA-2026-FR007` 只有手填名称、缺年份；另有缺年份且唯一来源的旧评估
`BA-LEGACY-FR007` 必须调原文人工核实。角色：甲 `JIA`（现场补录经办人，原补录号
`BL-2026-BP07-001` 持有人）、乙 `YI`（评估分析师，归属签认）、丙 `INTAKE_BING`
（接报席）、丁 `DING`（无关第三方）。

落地的业务不变量：

1. **候选定位不自动选首项**：`GET /candidates?name=北坡FR-007` 按稳定编码+林区返回
   跨年后选（`mode=cross_year_ambiguous, auto_select=false`）；已绑定评估一律按
   `fire_uid` 定位（`GET /fire-sources/{uid}/assessments`），另一年同简称记录不带入。
2. **旧记录原文核实**：`GET /assessments/{id}/origin-text` 调残页原文，
   `POST /assessments/{id}/origin-check` 登记核实结论；核实后仍不自动绑定。
3. **两个动作分离**：照片接收（`POST /supplements/{no}/photos`，按幂等键+sha256
   只收一次）与归属签认（`POST /candidates/{id}/sign-off`，乙凭可信底稿
   `DRAFT-2026-BP007` 更正位置，候选修订 0→1）互不触发；火点未定前照片始终挂原候选号。
4. **接手凭条与修订锁**：接报席 `POST /assessments/{id}/handover-receipts` 领凭条，
   `POST /candidates/{id}/reopen-handover` 从原候选重开请求；请求绑定
   `binding_revision`，关联被签认变更后，陈旧请求 `advance` 一律
   `409 ASSOCIATION_CHANGED` 且零写入（种子旧请求 `HO-2026-0001` 即用于验证）。
5. **证据认领授权与防串年**：归属后只有原上传人甲或持有效凭条的接报席能
   `POST /supplements/{no}/claim-evidence`；丁认领 `403 CLAIM_FORBIDDEN`；
   认领目标必须等于签认火点，认领到 2025 会 `409 CLAIM_TARGET_MISMATCH`；
   认领只建引用链接（`evidence_links`，照片不复制不移动），重复认领幂等。
6. **路径B 不静默带入**：`POST /fire-sources/{fuid}/supplements` 从已确认新火情
   发起的是空补报单；原候选照片只能经显式认领进入该火情案件，2025 案件证据计数恒为 0。
7. **断连恢复与恰好一次**：`POST /supplements/{no}/disconnect` 断开后断连片段
   `409 UPLOAD_SESSION_DISCONNECTED`；`POST /supplements/{no}/restore` 沿用同一补录号；
   重放同批片段返回 `duplicate=true` 与原回执，待核箱 `GET /pending-box`
   核对每片一条存储回执。
8. **来源回执板** `GET /source-receipts` 让接报席查清 `SRC-RCP-BA2025=已办`、
   `SRC-RCP-BA2026` 从 `缺归属核实` 走到 `补报已提交（证据已认领）`、
   `SRC-RCP-LEG=原文已核实·待人工归属判定`。

### 一键验收

```bash
cd backend
.venv/bin/python scripts/verify_fr007_scenario.py
# 或在仓库根目录：make verify-fr007
```

脚本在独立临时 SQLite 上以线程内 uvicorn 启动真实 HTTP 服务，按任务协议编排
甲上传一半 → 乙签认 → 陈旧请求拦截 → 路径A/路径B 权限与流向 → 认领矩阵 →
断连/恢复/幂等核对，共 **65 项断言**，全部通过时退出码 0，并生成
`backend/scripts/FR007_VERIFICATION_REPORT.md`（含逐项证据与需求条款覆盖映射）。
也可用 `FR007_BASE_URL=http://127.0.0.1:8000` 让脚本验收已启动的后端。

前端专席（`frontend/src/views/BurnAttributionView.vue` +
`frontend/src/api/burn-attribution.ts`）提供身份切换、候选查询、签认、凭条/接手、
认领、上传/断连/恢复、待核箱与审计流的完整操作界面；`npm run typecheck` 与
`npm run build` 均通过。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
