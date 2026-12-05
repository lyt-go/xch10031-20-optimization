<template>
  <section class="page attr-page" data-testid="burn-attribution-page">
    <header class="page-head">
      <div>
        <h2>过火评估归属补报专席</h2>
        <p class="page-desc">
          跨年简称 FR-007（2025/2026 北坡共用）的候选定位、照片原候选挂接、乙的归属签认、
          接报席接手凭条与补报、证据认领授权、断连恢复与幂等接收。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="attr-refresh" type="button" :disabled="busy" @click="refresh">刷新数据</button>
        <button class="btn primary" data-testid="attr-reset" type="button" :disabled="busy" @click="resetScenario">
          重置 FR-007 情景
        </button>
      </div>
    </header>

    <!-- 身份切换：所有操作都以当前身份发出，权限拒绝会原样展示 -->
    <div class="actor-bar">
      <span class="actor-label">当前身份：</span>
      <button
        v-for="person in ACTORS"
        :key="person.id"
        class="actor-chip"
        :class="{ active: actor.id === person.id }"
        :data-testid="`actor-${person.id}`"
        type="button"
        @click="actor = person"
      >
        <strong>{{ person.name }}</strong>
        <em>{{ roleLabel(person.role) }}</em>
      </button>
      <span class="actor-hint">切换到乙/丙/丁后执行对应动作，可观察 403 权限拦截。</span>
    </div>

    <!-- 操作反馈 -->
    <div class="feedback" :class="{ error: lastError }" data-testid="attr-feedback">
      <span class="feedback-dot" />
      <div class="feedback-body">
        <p v-if="lastMessage" class="feedback-msg">{{ lastMessage }}</p>
        <p v-else class="feedback-msg muted">就绪：按下方引导顺序操作，或直接点击任意动作。</p>
        <ul v-if="logs.length" class="log-list">
          <li v-for="(item, idx) in logs" :key="idx" :class="{ fail: !item.ok }">
            <span class="log-time">{{ item.at }}</span>
            <span>{{ item.text }}</span>
          </li>
        </ul>
      </div>
    </div>

    <!-- 引导步骤 -->
    <div class="guide-card">
      <h3>验收情景引导（与后端 scripts/verify_fr007_scenario.py 同一协议）</h3>
      <ol class="guide-steps">
        <li><span class="tag tag-field">甲 · 现场</span> 在两个年份 FR-007 上下文打开待核记录，用原补录号 <code>BL-2026-BP07-001</code> 上传前半组 4 张照片。</li>
        <li><span class="tag tag-assessor">乙 · 评估</span> 选可信底稿 <code>DRAFT-2026-BP007</code> 签认今年（2026）北坡北沟火点，候选修订 0→1。</li>
        <li>变更前的旧接手请求 <code>HO-2026-0001</code> 继续办理应被 <code>ASSOCIATION_CHANGED</code> 拒绝且零写入。</li>
        <li><span class="tag tag-intake">丙 · 接报席</span> 签发接手凭条 → 从原候选重新打开接手请求 → 继续办理。</li>
        <li><span class="tag tag-field">甲 · 现场</span> 从新火情 <code>FS-FR007-2026</code> 发起空的现场补报单；旧照片不静默流入。</li>
        <li><span class="tag tag-field">甲 · 现场</span> 显式认领 4 张照片到 F26；丁认领被 403；认领到 F25 被 409 串年拦截。</li>
        <li>断开上传 → 断连重发被拒 → 恢复原补录号 → 重放同批片段，待核箱核对每片只接收一次。</li>
      </ol>
    </div>

    <div class="grid-2">
      <!-- 候选定位 -->
      <section class="panel" data-testid="candidate-panel">
        <h3>① 候选定位（手填名称 → 稳定火情来源）</h3>
        <form class="inline-form" @submit.prevent="queryCandidates">
          <input v-model="candidateQuery" data-testid="candidate-query" placeholder="如：北坡FR-007" />
          <button class="btn primary" data-testid="candidate-query-btn" type="submit" :disabled="busy">查询候选</button>
        </form>
        <div v-if="resolution" class="resolution-meta">
          <span class="badge" :class="`mode-${resolution.mode}`">{{ modeLabel(resolution.mode) }}</span>
          <span class="muted">auto_select = {{ String(resolution.auto_select) }}（系统永不自动取第一项）</span>
        </div>
        <ul v-if="resolution?.warnings?.length" class="warnings">
          <li v-for="(w, i) in resolution.warnings" :key="i">⚠️ {{ w }}</li>
        </ul>
        <div class="candidate-cards">
          <article v-for="c in resolution?.candidates ?? []" :key="c.fire_uid" class="candidate-card">
            <header>
              <strong>{{ c.display_name }}</strong>
              <span class="badge year">{{ c.year }} 年</span>
            </header>
            <p class="mono">{{ c.fire_uid }} · {{ c.code }} · {{ c.region }}</p>
            <p>位置：{{ c.precise_location || c.source_status }}</p>
            <p class="muted">绑定评估：{{ c.bound_assessment_id }}（{{ c.bound_assessment_status }} / {{ c.binding_mode }}）</p>
            <div class="row-actions">
              <button class="btn small" :data-testid="`open-context-${c.year}`" type="button"
                      @click="openContext(c.fire_uid)">以此年份上下文打开待核</button>
            </div>
          </article>
        </div>
        <div v-if="resolution?.manual_verify?.length" class="manual-box">
          <h4>旧记录原文核实队列（缺年份 / 单一来源）</h4>
          <div v-for="m in resolution.manual_verify" :key="m.assessment_id" class="manual-item">
            <div>
              <strong>{{ m.assessment_id }}</strong> {{ m.title }}
              <span class="badge warn">需人工核实原文</span>
              <p class="muted">{{ m.message }}</p>
            </div>
            <div class="row-actions">
              <button class="btn small" type="button" @click="showOrigin(m.assessment_id)">调取原文</button>
              <button class="btn small primary" type="button" @click="originConfirm(m.assessment_id)">登记核实（确认年份）</button>
            </div>
          </div>
          <pre v-if="originText" class="origin-text">{{ originText }}</pre>
        </div>
      </section>

      <!-- 来源回执 -->
      <section class="panel" data-testid="receipt-panel">
        <h3>② 评估来源回执（哪件已办 / 哪些缺归属核实）</h3>
        <table class="data-table compact">
          <thead>
            <tr><th>回执号</th><th>评估</th><th>定位来源</th><th>状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in state?.source_receipts ?? []" :key="r.receipt_no"
                :data-testid="`receipt-${r.receipt_no}`">
              <td class="mono">{{ r.receipt_no }}</td>
              <td>{{ r.assessment_id }}</td>
              <td class="mono">{{ r.fire_uid || '—' }}<br /><span class="muted">{{ r.located_by }}</span></td>
              <td><span class="badge" :class="receiptBadgeClass(r.state)">{{ r.state }}</span></td>
            </tr>
          </tbody>
        </table>

        <h3 class="gap">③ 真实火情来源（按 fire_uid 定位）</h3>
        <table class="data-table compact">
          <thead>
            <tr><th>来源</th><th>年份/简称</th><th>位置/状态</th><th>证据</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in state?.fire_sources ?? []" :key="s.fire_uid">
              <td class="mono">{{ s.fire_uid }}</td>
              <td>{{ s.year }} · {{ s.code }} · {{ s.region }}</td>
              <td>{{ s.precise_location || s.hand_filled_location }}<br /><span class="muted">{{ s.status }}</span></td>
              <td>{{ s.evidence_photo_count }} 张 / {{ s.evidence_link_count }} 链</td>
            </tr>
          </tbody>
        </table>
      </section>
    </div>

    <!-- 原候选补录 + 照片 -->
    <section class="panel" data-testid="supplement-panel">
      <h3>④ 原候选补录号 {{ BLJ }}（照片挂原候选，断连可恢复、幂等接收）</h3>
      <div v-for="s in candidateSupplements" :key="s.supplement_no" class="supp-block">
        <div class="supp-head">
          <div>
            <strong>{{ s.supplement_no }}</strong>
            <span class="badge" :class="s.fire_uid ? 'ok' : 'warn'">{{ s.attribution_state }}</span>
            <span class="badge">{{ s.status }}</span>
            <span class="muted">持有人：{{ s.owner_name }}（{{ s.owner_id }}） · 候选：{{ s.candidate_id }} · 通道：{{ s.upload_session?.connected ? '已连接' : '已断开' }}</span>
          </div>
          <div class="row-actions wrap">
            <button class="btn small primary" data-testid="upload-half" type="button" :disabled="busy" @click="uploadHalf(s.supplement_no)">甲上传前半组 P01–P04</button>
            <button class="btn small" data-testid="replay-half" type="button" :disabled="busy" @click="replayHalf(s.supplement_no)">重放 P01–P04（验幂等）</button>
            <button class="btn small" data-testid="disconnect" type="button" :disabled="busy" @click="disconnect(s.supplement_no)">断开上传</button>
            <button class="btn small primary" data-testid="restore" type="button" :disabled="busy" @click="restore(s.supplement_no)">恢复原补录</button>
          </div>
        </div>
        <table class="data-table compact photo-table">
          <thead><tr><th>照片</th><th>序号</th><th>文件</th><th>sha256 前12位</th><th>接收回执</th><th>回执次数</th></tr></thead>
          <tbody>
            <tr v-for="p in s.received" :key="p.photo_id" :data-testid="`photo-${p.photo_id}`">
              <td>{{ p.photo_id }}</td><td>{{ p.seq }}</td><td>{{ p.filename }}</td>
              <td class="mono">{{ p.sha256.slice(0, 12) }}</td>
              <td class="mono">{{ p.receipt_no }}</td><td>{{ p.receipt_count }}</td>
            </tr>
            <tr v-if="!s.received.length"><td colspan="6" class="empty-state">尚未接收照片（点击“甲上传前半组”）</td></tr>
          </tbody>
        </table>
        <p class="muted">已收 {{ s.photo_count }} 张（唯一 {{ s.unique_photo_count }}）；重复确认计数 {{ s.duplicate_ack_count }}；
          认领：{{ s.claim ? `${s.claim.link_no} → ${s.claim.fire_uid}（${s.claim.claimant_name}）` : '尚未显式认领' }}</p>
        <div class="row-actions wrap">
          <button class="btn small primary" data-testid="claim-f26" type="button" :disabled="busy"
                  @click="claim(s.supplement_no, F26)">显式认领照片 → 2026 F26（甲）</button>
          <button class="btn small danger" data-testid="claim-f25" type="button" :disabled="busy"
                  @click="claim(s.supplement_no, F25)">尝试认领 → 2025 F25（应 409 串年）</button>
        </div>
      </div>
    </section>

    <div class="grid-2">
      <!-- 归属签认 -->
      <section class="panel" data-testid="signoff-panel">
        <h3>⑤ 火情归属签认（乙 · 独立动作）</h3>
        <div v-if="candidate" class="candidate-state">
          <p>候选号 <code>{{ candidate.candidate_id }}</code>：{{ candidate.query_name }} ｜ 状态：
            <span class="badge" :class="candidate.attribution ? 'ok' : 'warn'">{{ candidate.status }}</span>
            ｜ 关联修订 <strong>{{ candidate.association_revision }}</strong></p>
          <p v-if="candidate.attribution" class="attribution-line">
            已签认 → <strong>{{ candidate.attribution.fire_uid }}</strong>（{{ candidate.attribution.by_name }} / 底稿 {{ candidate.attribution.draft_id }}）<br />
            更正位置：{{ candidate.attribution.corrected_location }}
          </p>
          <div class="row-actions wrap">
            <button class="btn primary" data-testid="signoff-2026" type="button" :disabled="busy" @click="signOff2026">
              乙凭 DRAFT-2026-BP007 签认今年 F26
            </button>
            <button class="btn danger" data-testid="signoff-2025-attempt" type="button" :disabled="busy" @click="signOff2025Attempt">
              已签认后改签 F25（应 409）
            </button>
          </div>
        </div>
      </section>

      <!-- 接手办理 -->
      <section class="panel" data-testid="handover-panel">
        <h3>⑥ 接报席接手凭条与补报（丙 · INTAKE）</h3>
        <p class="muted">最近凭条：<code>{{ lastReceiptNo || latestReceiptNo || '未签发' }}</code>
          ｜ 最近接手请求：<code>{{ lastRequestNo || latestRequestNo || '未重开' }}</code></p>
        <div class="row-actions wrap">
          <button class="btn primary" data-testid="issue-receipt" type="button" :disabled="busy" @click="issueReceipt">签发评估补报接手凭条</button>
          <button class="btn primary" data-testid="reopen-handover" type="button" :disabled="busy" @click="reopenHandover">从原候选重新打开接手请求</button>
          <button class="btn" data-testid="advance-continue" type="button" :disabled="busy" @click="advance('continue')">继续办理</button>
          <button class="btn" data-testid="adopt-evidence" type="button" :disabled="busy" @click="adoptEvidence">凭条援引照片</button>
          <button class="btn primary" data-testid="submit-handover" type="button" :disabled="busy" @click="advance('submit')">提交补报</button>
          <button class="btn danger" data-testid="stale-advance" type="button" :disabled="busy" @click="advanceSeedStale">旧请求 HO-2026-0001 继续（应 409）</button>
        </div>
        <h4 class="gap">路径B：从新火情发起现场补报</h4>
        <div class="row-actions wrap">
          <button class="btn primary" data-testid="create-new-supplement" type="button" :disabled="busy" @click="createFireSupplement">
            从 F26 发起全新现场补报单（空单）
          </button>
          <span v-if="newSupplement" class="badge ok">新单 {{ newSupplement }}：{{ newSupplementView?.photo_count ?? 0 }} 张照片</span>
        </div>
      </section>
    </div>

    <!-- 审计流 -->
    <section class="panel" data-testid="events-panel">
      <h3>⑦ 审计事件流（独立动作与拦截均留痕）</h3>
      <div class="timeline-log events-log">
        <p v-for="e in state?.events ?? []" :key="e.seq" class="event-line" :data-testid="`event-${e.type}`">
          <span class="event-time">{{ e.at }}</span>
          <span class="event-actor">{{ e.actor_id }}</span>
          <span class="event-type">{{ e.type }}</span>
          <span>{{ e.message }}</span>
        </p>
      </div>
    </section>

    <footer class="page-foot">
      <span>后端验收：<code>cd backend &amp;&amp; .venv/bin/python scripts/verify_fr007_scenario.py</code>（65 项断言）</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { burnRequest, photoPayload, type ActorRef } from '@/api/burn-attribution'

const BLJ = 'BL-2026-BP07-001'
const CAND = 'CAND-FR007-BEIPO'
const F25 = 'FS-FR007-2025'
const F26 = 'FS-FR007-2026'
const BA26 = 'BA-2026-FR007'
const HO_SEED = 'HO-2026-0001'
const TOK_SEED = 'TOK-HO-SEED-0001'
const DRAFT26 = 'DRAFT-2026-BP007'
const LOC26 = '北坡北沟（E116.521, N40.183）'

const ACTORS: ActorRef[] = [
  { id: 'JIA', role: 'FIELD', name: '甲' },
  { id: 'YI', role: 'ASSESSOR', name: '乙' },
  { id: 'INTAKE_BING', role: 'INTAKE', name: '丙（接报席）' },
  { id: 'DING', role: 'FIELD', name: '丁' },
]

const actor = ref<ActorRef>(ACTORS[0])
const busy = ref(false)
const state = ref<any>(null)
const resolution = ref<any>(null)
const candidateQuery = ref('北坡FR-007')
const originText = ref('')
const lastMessage = ref('')
const lastError = ref(false)
const errorMessage = ref('')
const logs = ref<{ at: string; ok: boolean; text: string }[]>([])
const lastReceiptNo = ref('')
const lastRequestNo = ref('')
const lastToken = ref('')
const newSupplement = ref('')

const candidateSupplements = computed<any[]>(
  () => (state.value?.supplements ?? []).filter((s: any) => s.kind === 'candidate_evidence'),
)
const candidate = computed<any>(() => (state.value?.candidates ?? []).find((c: any) => c.candidate_id === CAND) ?? null)
const latestReceiptNo = computed(() => {
  const list = state.value?.handover_receipts ?? []
  return list.length ? list[list.length - 1].receipt_no : ''
})
const latestRequestNo = computed(() => {
  const list = (state.value?.handover_requests ?? []).filter((h: any) => h.candidate_id === CAND)
  return list.length ? list[list.length - 1].request_no : ''
})
const newSupplementView = computed<any>(() =>
  (state.value?.supplements ?? []).find((s: any) => s.supplement_no === newSupplement.value) ?? null,
)

function roleLabel(role: string) {
  return { FIELD: '现场补录', ASSESSOR: '评估签认', INTAKE: '接报席', UNKNOWN: '匿名' }[role] ?? role
}
function modeLabel(mode: string) {
  return {
    cross_year_ambiguous: '跨年歧义 · 需签认',
    single_source_candidate: '单一候选',
    no_candidate: '无候选',
  }[mode] ?? mode
}
function receiptBadgeClass(stateName: string) {
  if (stateName === '已办') return 'ok'
  if (stateName.includes('已提交')) return 'ok'
  if (stateName.includes('核实')) return 'warn'
  return 'info'
}
function nowTime() {
  return new Date().toLocaleTimeString('zh-CN', { hour12: false })
}

function addLog(ok: boolean, text: string) {
  logs.value.unshift({ at: nowTime(), ok, text })
  if (logs.value.length > 30) logs.value.pop()
  lastError.value = !ok
  if (ok) {
    lastMessage.value = text
    errorMessage.value = ''
  } else {
    errorMessage.value = text
  }
}

async function refresh() {
  // /state 直接返回聚合文档（来源/评估/候选/回执/补录视图/请求/链接/事件）
  state.value = await burnRequest<any>('/state')
}

async function queryCandidates() {
  await withAction('候选查询', async () => {
    const q = encodeURIComponent(candidateQuery.value.trim() || 'FR-007')
    resolution.value = await burnRequest(`/candidates?name=${q}`, { actor: actor.value })
    return `解析模式 ${resolution.value.mode}，候选 ${resolution.value.candidates.length} 个`
  }, false)
}

async function withAction(label: string, fn: () => Promise<{ message?: string } | string>, reload = true) {
  if (busy.value) return
  busy.value = true
  try {
    const result = await fn()
    const text = typeof result === 'string' ? result : result?.message ?? '操作完成'
    addLog(true, `${label}：${text}`)
    if (reload) await refresh().catch(() => undefined)
  } catch (error: any) {
    const code = error?.code ? ` [${error.code}]` : ''
    addLog(false, `${label}被拒${code}：${error?.message ?? error}`)
  } finally {
    busy.value = false
  }
}

async function resetScenario() {
  await withAction('重置情景', async () => {
    await burnRequest('/reset', { method: 'POST' })
    lastReceiptNo.value = ''
    lastRequestNo.value = ''
    lastToken.value = ''
    newSupplement.value = ''
    originText.value = ''
    resolution.value = null
    return '已恢复 FR-007 初始基线'
  })
  await queryCandidates()
}

async function openContext(fireUid: string) {
  await withAction(`打开${fireUid}年份待核`, () =>
    burnRequest(`/candidates/${CAND}/open-pending`, {
      method: 'POST', actor: actor.value, body: { preferred_fire_uid: fireUid },
    }).then((r: any) => `原补录号 ${r.supplement.supplement_no}（两个年份上下文同号）`),
  )
}

async function showOrigin(assessmentId: string) {
  await withAction('调取旧记录原文', async () => {
    const r = await burnRequest<{ origin_text: string }>(`/assessments/${assessmentId}/origin-text`, { actor: actor.value })
    originText.value = r.origin_text || ''
    return '已返回残页原文'
  }, false)
}

async function originConfirm(assessmentId: string) {
  await withAction('登记原文核实', () =>
    burnRequest(`/assessments/${assessmentId}/origin-check`, {
      method: 'POST', actor: actor.value,
      body: { result: 'confirmed_year', note: '前端专席经办人核对原文' },
    }).then((r: any) => r.message),
  )
}

async function uploadHalf(supplementNo: string) {
  await withAction('上传前半组照片', async () => {
    let last = ''
    for (let i = 1; i <= 4; i++) {
      const payload = await photoPayload(i, supplementNo)
      const r = await burnRequest<any>(`/supplements/${supplementNo}/photos`, {
        method: 'POST', actor: actor.value, body: payload,
      })
      last = `P0${i} 回执 ${r.receipt_no}${r.duplicate ? '（重复确认）' : ''}`
    }
    return last
  })
}

async function replayHalf(supplementNo: string) {
  await withAction('重放前半组（幂等）', async () => {
    const dups: string[] = []
    for (let i = 1; i <= 4; i++) {
      const payload = await photoPayload(i, supplementNo)
      const r = await burnRequest<any>(`/supplements/${supplementNo}/photos`, {
        method: 'POST', actor: actor.value, body: payload,
      })
      if (r.duplicate) dups.push(`P0${i}`)
    }
    return `4 个片段重放，重复确认：${dups.join('、') || '无'}`
  })
}

async function disconnect(supplementNo: string) {
  await withAction('断开上传', () =>
    burnRequest(`/supplements/${supplementNo}/disconnect`, { method: 'POST', actor: actor.value, body: {} })
      .then((r: any) => r.message),
  )
}

async function restore(supplementNo: string) {
  await withAction('恢复原补录', () =>
    burnRequest(`/supplements/${supplementNo}/restore`, { method: 'POST', actor: actor.value, body: {} })
      .then((r: any) => `${r.message}（same_record=${r.supplement.same_record}）`),
  )
}

async function claim(supplementNo: string, fireUid: string) {
  await withAction(`认领照片到 ${fireUid}`, () =>
    burnRequest(`/supplements/${supplementNo}/claim-evidence`, {
      method: 'POST', actor: actor.value, body: { fire_uid: fireUid },
    }).then((r: any) => r.message),
  )
}

async function signOff2026() {
  await withAction('乙归属签认 2026', () =>
    burnRequest(`/candidates/${CAND}/sign-off`, {
      method: 'POST', actor: actor.value,
      body: {
        fire_uid: F26, draft_id: DRAFT26, corrected_location: LOC26,
        expected_revision: candidate.value?.association_revision ?? 0,
        note: '专席操作：可信底稿互证今年北坡北沟火点',
      },
    }).then((r: any) => r.message),
  )
}

async function signOff2025Attempt() {
  await withAction('改签 2025 尝试', () =>
    burnRequest(`/candidates/${CAND}/sign-off`, {
      method: 'POST', actor: actor.value,
      body: { fire_uid: F25, draft_id: 'DRAFT-2025-BP007', expected_revision: 1 },
    }).then((r: any) => r.message),
  )
}

async function issueReceipt() {
  await withAction('签发接手凭条', async () => {
    const r = await burnRequest<any>(`/assessments/${BA26}/handover-receipts`, {
      method: 'POST', actor: actor.value, body: {},
    })
    lastReceiptNo.value = r.receipt.receipt_no
    return `${r.message} 凭条号 ${lastReceiptNo.value}`
  })
}

async function reopenHandover() {
  await withAction('从原候选重新打开接手请求', async () => {
    const receiptNo = lastReceiptNo.value || latestReceiptNo.value
    const r = await burnRequest<any>(`/candidates/${CAND}/reopen-handover`, {
      method: 'POST', actor: actor.value, body: { receipt_no: receiptNo },
    })
    lastRequestNo.value = r.request.request_no
    lastToken.value = r.request.session_token
    return `${r.message} 请求号 ${lastRequestNo.value}（修订 ${r.request.binding_revision}）`
  })
}

async function advance(step: 'continue' | 'submit') {
  const requestNo = lastRequestNo.value || latestRequestNo.value
  await withAction(`推进接手请求（${step}）`, () =>
    burnRequest(`/handover-requests/${requestNo}/advance`, {
      method: 'POST', actor: actor.value,
      body: { step, session_token: lastToken.value || undefined },
    }).then((r: any) => r.message),
  )
}

async function adoptEvidence() {
  const requestNo = lastRequestNo.value || latestRequestNo.value
  await withAction('接报席凭条援引照片', () =>
    burnRequest(`/handover-requests/${requestNo}/adopt-evidence`, {
      method: 'POST', actor: actor.value,
      body: { session_token: lastToken.value || undefined },
    }).then((r: any) => r.message),
  )
}

async function advanceSeedStale() {
  await withAction('旧请求 HO-2026-0001 继续', () =>
    burnRequest(`/handover-requests/${HO_SEED}/advance`, {
      method: 'POST', actor: actor.value,
      body: { step: 'continue', session_token: TOK_SEED },
    }).then((r: any) => r.message),
  )
}

async function createFireSupplement() {
  await withAction('从 F26 发起现场补报', async () => {
    const r = await burnRequest<any>(`/fire-sources/${F26}/supplements`, {
      method: 'POST', actor: actor.value, body: { note: '专席路径B' },
    })
    newSupplement.value = r.supplement.supplement_no
    return `${r.message} 新单 ${newSupplement.value}`
  })
}

onMounted(async () => {
  try {
    await refresh()
    await queryCandidates()
  } catch (error: any) {
    addLog(false, `初始化失败：${error?.message ?? error}（请确认后端已启动在 8000 端口）`)
  }
})
</script>

<style scoped>
.attr-page { max-width: 1280px; }
.actor-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 12px; }
.actor-label { font-size: 13px; color: var(--muted); }
.actor-chip { border: 1px solid var(--border); background: #f8fafc; border-radius: 999px; padding: 4px 12px; cursor: pointer; display: inline-flex; flex-direction: column; align-items: flex-start; line-height: 1.2; }
.actor-chip strong { font-size: 13px; }
.actor-chip em { font-style: normal; font-size: 11px; color: var(--muted); }
.actor-chip.active { border-color: var(--brand); background: #eef4ff; box-shadow: 0 0 0 1px var(--brand) inset; }
.actor-hint { font-size: 12px; color: var(--muted); margin-left: 4px; }
.feedback { display: flex; gap: 10px; background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px; padding: 10px 12px; margin-bottom: 12px; }
.feedback.error { background: #fef3f2; border-color: #fecdca; }
.feedback-dot { width: 8px; height: 8px; border-radius: 50%; background: #16a34a; margin-top: 6px; flex-shrink: 0; }
.feedback.error .feedback-dot { background: #dc2626; }
.feedback-body { min-width: 0; flex: 1; }
.feedback-msg { margin: 0 0 4px; font-size: 13px; }
.feedback-msg.muted { color: var(--muted); }
.log-list { list-style: none; margin: 6px 0 0; padding: 0; max-height: 150px; overflow-y: auto; }
.log-list li { font-size: 12px; padding: 2px 0; border-bottom: 1px dashed #e5e7eb; display: flex; gap: 8px; }
.log-list li.fail { color: #b42318; }
.log-time { color: var(--muted); font-family: monospace; flex-shrink: 0; }
.guide-card, .panel { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; margin-bottom: 14px; }
.guide-card h3, .panel h3 { margin: 0 0 10px; font-size: 15px; }
.guide-card h4, .panel h4 { margin: 12px 0 6px; font-size: 13px; }
.guide-steps { margin: 0; padding-left: 20px; font-size: 13px; line-height: 1.9; }
.guide-steps code, .panel code { background: #f1f5f9; padding: 1px 5px; border-radius: 4px; font-size: 12px; }
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
@media (max-width: 1080px) { .grid-2 { grid-template-columns: 1fr; } }
.inline-form { display: flex; gap: 8px; margin-bottom: 10px; }
.inline-form input { flex: 1; border: 1px solid var(--border); border-radius: 6px; padding: 7px 10px; font-size: 13px; }
.resolution-meta { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; font-size: 12px; }
.badge { display: inline-block; font-size: 11px; padding: 2px 8px; border-radius: 999px; background: #eef2f7; color: #334155; border: 1px solid var(--border); white-space: nowrap; }
.badge.ok { background: #ecfdf3; color: #067647; border-color: #abefc6; }
.badge.warn { background: #fffaeb; color: #b54708; border-color: #fedf89; }
.badge.info { background: #eff8ff; color: #175cd3; border-color: #b2ddff; }
.badge.year { background: #eef4ff; color: #1f6feb; border-color: #c7dbfe; }
.badge.mode-cross_year_ambiguous { background: #fffaeb; color: #b54708; border-color: #fedf89; }
.badge.mode-single_source_candidate { background: #ecfdf3; color: #067647; border-color: #abefc6; }
.warnings { margin: 0 0 10px; padding-left: 18px; font-size: 12px; color: #b54708; }
.candidate-cards { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.candidate-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px; background: #fbfdff; }
.candidate-card header { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
.candidate-card p { margin: 6px 0; font-size: 12px; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
.muted { color: var(--muted); }
.row-actions { display: flex; gap: 6px; align-items: center; }
.row-actions.wrap { flex-wrap: wrap; margin-top: 8px; }
.btn.small { padding: 4px 10px; font-size: 12px; }
.btn.danger { border-color: #fecdca; color: #b42318; background: #fff5f4; }
.btn:disabled { opacity: 0.55; cursor: not-allowed; }
.compact th, .compact td { padding: 6px 8px; font-size: 12px; }
.gap { margin-top: 14px; }
.manual-box { margin-top: 12px; border-top: 1px dashed var(--border); padding-top: 8px; }
.manual-item { display: flex; justify-content: space-between; gap: 10px; align-items: flex-start; padding: 8px 0; border-bottom: 1px dashed #e5e7eb; }
.origin-text { white-space: pre-wrap; background: #1e293b; color: #e2e8f0; border-radius: 6px; padding: 10px; font-size: 12px; max-height: 220px; overflow-y: auto; }
.supp-block { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 12px; background: #fbfdff; }
.supp-head { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.supp-head > div:first-child { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 13px; }
.photo-table { margin: 6px 0; }
.candidate-state p { font-size: 13px; line-height: 1.8; }
.attribution-line { background: #ecfdf3; border: 1px solid #abefc6; border-radius: 6px; padding: 8px 10px; }
.events-log { max-height: 260px; }
.event-line { display: flex; gap: 10px; font-size: 12px; margin: 0; padding: 3px 0; border-bottom: 1px solid #263244; align-items: baseline; }
.event-time { color: #7dd3fc; font-family: monospace; flex-shrink: 0; }
.event-actor { color: #c4b5fd; font-family: monospace; flex-shrink: 0; width: 110px; }
.event-type { color: #fbbf24; font-family: monospace; flex-shrink: 0; width: 190px; }
.page-foot { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.tag { display: inline-block; font-size: 11px; padding: 0 6px; border-radius: 4px; margin-right: 2px; background: #eef4ff; color: #1f6feb; }
.tag-field { background: #ecfdf3; color: #067647; }
.tag-assessor { background: #fffaeb; color: #b54708; }
.tag-intake { background: #eff8ff; color: #175cd3; }
</style>
