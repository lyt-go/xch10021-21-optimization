<template>
  <section class="page tracing-page" data-testid="tracing-workbench">
    <header class="page-head">
      <div>
        <h2>污染溯源工作台</h2>
        <p class="page-desc">
          按实际回算覆盖区与目标时刻检索已验证回算情景；领用后关联排查记录，
          提交时冻结实际采用时段与命中地点。发布时间仅作审计，不参与命中判定。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/pollution_source" data-testid="back-to-pollution">回到排查入口</RouterLink>
        <RouterLink class="btn" to="/model_simulation" data-testid="goto-model">补报/登记回算运行</RouterLink>
      </div>
    </header>

    <!-- 1. 溯源候选检索：实际回算覆盖区 + 目标时刻 -->
    <section class="tracing-panel" data-testid="candidate-panel">
      <h3>溯源候选检索</h3>
      <form class="filter-bar" @submit.prevent="reloadCandidates(1)">
        <label class="filter-item">
          <span>目标点位（网格编号）</span>
          <input v-model="query.targetPoint" data-testid="trace-point" placeholder="如 G-101" required />
        </label>
        <label class="filter-item">
          <span>目标时刻</span>
          <input v-model="query.targetTime" data-testid="trace-time" type="datetime-local" required />
        </label>
        <label class="filter-item">
          <span>每页条数</span>
          <select v-model.number="query.size" data-testid="trace-size">
            <option :value="1">1</option>
            <option :value="5">5</option>
            <option :value="10">10</option>
          </select>
        </label>
        <button class="btn primary" data-testid="trace-query" type="submit">检索已验证场次</button>
      </form>
      <p v-if="candidateError" class="error-text" data-testid="trace-error">{{ candidateError }}</p>

      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr>
            <th>#</th><th>模拟主题</th><th>监测站点</th><th>阈值条件</th><th>输入参数（模型参数区别）</th>
            <th>覆盖点位</th><th>实际覆盖时段</th><th>发布时间</th><th>验证状态</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, index) in candidates" :key="String(row.id)" :data-testid="`candidate-row-${row.id}`">
            <td>{{ (candidatePage - 1) * query.size + index + 1 }}</td>
            <td>{{ row['模拟主题'] }}</td>
            <td>{{ row['监测站点'] }}</td>
            <td>{{ row['阈值条件'] }}</td>
            <td class="param-cell">{{ row['输入参数'] }}</td>
            <td>{{ formatPoints(row['覆盖点位']) }}</td>
            <td>{{ row['覆盖开始时间'] }} 至 {{ row['覆盖结束时间'] }}</td>
            <td>{{ row['发布时间'] }}</td>
            <td><span class="badge badge-ok">{{ row['验证状态'] }}</span></td>
            <td class="row-actions">
              <button class="link" type="button" data-testid="adopt-first" @click="adopt(row)">
                领用为溯源依据
              </button>
            </td>
          </tr>
          <tr v-if="!candidates.length">
            <td colspan="10" class="empty-state">没有同时覆盖该目标点位与目标时刻的已验证场次</td>
          </tr>
        </tbody>
      </table></div>

      <footer class="pager" data-testid="candidate-pager">
        <button class="btn" type="button" :disabled="candidatePage <= 1" @click="reloadCandidates(candidatePage - 1)">上一页</button>
        <span>第 {{ candidatePage }} / {{ totalPages }} 页，共 {{ candidateTotal }} 个有效依据</span>
        <button class="btn" type="button" :disabled="candidatePage >= totalPages" @click="reloadCandidates(candidatePage + 1)">下一页</button>
      </footer>
    </section>

    <!-- 2. 排查记录与依据回查 -->
    <section class="tracing-panel" data-testid="pollution-panel">
      <h3>排查记录与依据回查</h3>
      <div class="two-col">
        <div class="table-scroll"><table class="data-table">
          <thead>
            <tr><th>id</th><th>排查区域</th><th>目标点位/时刻</th><th>状态</th><th>依据有效性</th><th>下一次确认来源资格</th></tr>
          </thead>
          <tbody>
            <tr
              v-for="row in pollutionRows"
              :key="String(row.id)"
              class="selectable-row"
              :class="{ selected: selectedId === row.id }"
              :data-testid="`pollution-row-${row.id}`"
              @click="selectedId = Number(row.id)"
            >
              <td>{{ row.id }}</td>
              <td>{{ row['排查区域'] }}</td>
              <td>{{ row['目标点位'] }}<br />{{ row['目标时刻'] }}</td>
              <td>{{ row.status }}</td>
              <td><span class="badge" :class="basisClass(row)">{{ row['依据状态'] }}</span></td>
              <td>
                <span v-if="row['可确认来源']" class="badge badge-ok">可确认来源</span>
                <span v-else class="badge badge-warn">需重新确认取证点</span>
              </td>
            </tr>
          </tbody>
        </table></div>

        <article v-if="selected" class="basis-detail" data-testid="basis-detail">
          <h4>排查记录 #{{ selected.id }}：{{ selected['排查区域'] }}</h4>
          <p class="basis-tip" :class="basisClass(selected)">{{ selected['提示'] }}</p>
          <dl class="dag-detail">
            <dt>当前状态</dt><dd>{{ selected.status }}</dd>
            <dt>可按原领用依据巡查</dt><dd>{{ selected['可巡查'] ? '可以，依据仍有效' : '不可以，需重新确认' }}</dd>
            <dt>领用情景</dt>
            <dd>
              <template v-if="selected['领用情景id']">模拟记录 #{{ selected['领用情景id'] }}（{{ selected['领用依据']?.['阈值条件'] }}）</template>
              <template v-else>未领用</template>
            </dd>
            <dt>命中地点</dt><dd>{{ selected['领用依据']?.['命中地点'] ?? '—' }}</dd>
            <dt>实际采用时段</dt>
            <dd v-if="selected['领用依据']?.['实际采用时段']">
              {{ selected['领用依据']['实际采用时段'].开始 }} 至 {{ selected['领用依据']['实际采用时段'].结束 }}
            </dd>
            <dd v-else>—</dd>
            <dt>提交时冻结快照</dt>
            <dd v-if="selected['提交时依据快照']">
              命中 {{ selected['提交时依据快照']['命中地点'] }}；
              时段 {{ selected['提交时依据快照']['实际采用时段']?.['开始'] }} 至
              {{ selected['提交时依据快照']['实际采用时段']?.['结束'] }}
            </dd>
            <dd v-else>尚未提交，无快照</dd>
          </dl>
          <div class="row-actions">
            <button class="btn" type="button" data-testid="use-target" @click="searchWithSelectedTarget">
              用此目标点位/时刻检索候选
            </button>
            <button class="btn" type="button" @click="pollutionAction('开始排查')">开始排查</button>
            <button class="btn" type="button" data-testid="submit-pollution" @click="pollutionAction('提交结果')">提交结果</button>
            <button
              class="btn primary"
              type="button"
              :disabled="!selected['可确认来源']"
              :title="selected['可确认来源'] ? '' : '依据失效，需重新领用有效场次'"
              data-testid="confirm-source"
              @click="pollutionAction('确认来源')"
            >确认来源</button>
          </div>
          <p v-if="actionError" class="error-text" data-testid="action-error">{{ actionError }}</p>
          <details v-if="selected['领用历史']?.length" class="adopt-history">
            <summary>领用历史（{{ selected['领用历史'].length }} 次）</summary>
            <ul>
              <li v-for="(item, i) in selected['领用历史']" :key="i">
                模拟记录 #{{ item['模拟记录id'] }}，命中 {{ item['命中地点'] }}，目标时刻 {{ item['目标时刻'] }}
              </li>
            </ul>
          </details>
        </article>
      </div>
    </section>

    <!-- 3. 已验证场次覆盖边界维护（验证员） -->
    <section class="tracing-panel" data-testid="boundary-panel">
      <h3>已验证场次覆盖边界维护</h3>
      <p class="page-desc">仅已验证场次允许更正边界；更正后排查入口会实时回查，失效依据立即变为「需重新确认」。</p>
      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr><th>id</th><th>模拟主题</th><th>当前覆盖点位</th><th>当前覆盖时段</th><th>边界更正</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in verifiedModels" :key="String(row.id)" :data-testid="`boundary-row-${row.id}`">
            <td>{{ row.id }}</td>
            <td>{{ row['模拟主题'] }}</td>
            <td>{{ formatPoints(row['覆盖点位']) }}</td>
            <td>{{ row['覆盖开始时间'] }} 至 {{ row['覆盖结束时间'] }}</td>
            <td>
              <form class="boundary-form" @submit.prevent="correctBoundary(row)">
                <input
                  v-model="boundaryDrafts[row.id]"
                  :data-testid="`boundary-input-${row.id}`"
                  placeholder="覆盖点位，逗号分隔，如 G-102,G-103"
                />
                <button class="btn" type="button" @click="toggleTimeEditor(row)">更正时段（可选）</button>
                <div v-if="timeEditorId === row.id" class="boundary-time">
                  <input v-model="boundaryTime[row.id].start" type="datetime-local" title="覆盖开始时间" />
                  <input v-model="boundaryTime[row.id].end" type="datetime-local" title="覆盖结束时间" />
                </div>
                <button class="btn primary" type="submit" :data-testid="`boundary-submit-${row.id}`">提交更正</button>
              </form>
            </td>
          </tr>
        </tbody>
      </table></div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  listEntries,
  runAction,
  traceCandidates,
} from '@/api/backend-service'
import type { EntryRow, PollutionRow } from '@/data/types'

const query = ref({ targetPoint: 'G-101', targetTime: '2026-11-20T08:00', size: 5 })
const candidates = ref<EntryRow[]>([])
const candidatePage = ref(1)
const candidateTotal = ref(0)
const candidateError = ref('')

const pollutionRows = ref<PollutionRow[]>([])
const modelRows = ref<EntryRow[]>([])
const selectedId = ref<number | null>(null)
const actionError = ref('')

const boundaryDrafts = ref<Record<number, string>>({})
const boundaryTime = ref<Record<number, { start: string; end: string }>>({})
const timeEditorId = ref<number | null>(null)

const totalPages = computed(() => Math.max(1, Math.ceil(candidateTotal.value / query.value.size)))
const selected = computed<PollutionRow | null>(
  () => pollutionRows.value.find((row) => row.id === selectedId.value) ?? null,
)
const verifiedModels = computed(() => modelRows.value.filter((row) => row.status === '已验证'))

function formatPoints(value: unknown): string {
  return Array.isArray(value) ? value.join('，') : String(value ?? '')
}

function basisClass(row: EntryRow): string {
  const status = String(row['依据状态'] ?? '')
  if (status === '有效') return 'badge-ok'
  if (status === '需重新确认') return 'badge-warn'
  return 'badge-muted'
}

async function reloadCandidates(page = candidatePage.value) {
  candidateError.value = ''
  try {
    const result = await traceCandidates({
      targetPoint: query.value.targetPoint,
      targetTime: query.value.targetTime,
      page,
      size: query.value.size,
    })
    candidates.value = result.items
    candidateTotal.value = result.total
    candidatePage.value = result.page
  } catch (error) {
    candidates.value = []
    candidateTotal.value = 0
    candidateError.value = error instanceof Error ? error.message : '溯源候选检索失败'
  }
}

async function reloadPollution() {
  const result = await listEntries('pollution_source', {})
  pollutionRows.value = result.items as PollutionRow[]
  if (selectedId.value === null && result.items.length) {
    selectedId.value = Number(result.items[0].id)
  }
}

async function reloadModels() {
  const result = await listEntries('model_simulation', {})
  modelRows.value = result.items
  for (const row of result.items) {
    if (boundaryDrafts.value[Number(row.id)] === undefined) {
      boundaryDrafts.value[Number(row.id)] = formatPoints(row['覆盖点位'])
      boundaryTime.value[Number(row.id)] = {
        start: String(row['覆盖开始时间'] ?? ''),
        end: String(row['覆盖结束时间'] ?? ''),
      }
    }
  }
}

async function reloadAll() {
  await Promise.all([reloadCandidates(), reloadPollution(), reloadModels()])
}

async function adopt(row: EntryRow) {
  if (!selectedId.value) {
    actionError.value = '请先在下方选择一条排查记录'
    return
  }
  actionError.value = ''
  const result = await runAction('pollution_source', selectedId.value, '领用情景', {
    模拟记录id: row.id,
    目标点位: query.value.targetPoint,
    目标时刻: query.value.targetTime,
  })
  if (!result.ok) {
    actionError.value = result.message
    return
  }
  await reloadAll()
}

async function pollutionAction(action: string) {
  if (!selectedId.value) return
  actionError.value = ''
  const result = await runAction('pollution_source', selectedId.value, action)
  if (!result.ok) {
    actionError.value = result.message
    return
  }
  await reloadAll()
}

/** 用所选排查记录的目标点位/时刻回填检索条件并重新查候选，打通排查入口闭环。 */
async function searchWithSelectedTarget() {
  if (!selected.value) return
  const point = String(selected.value['目标点位'] ?? '').trim()
  const moment = String(selected.value['目标时刻'] ?? '').trim()
  if (!point || !moment) {
    actionError.value = '该排查记录缺少目标点位或目标时刻'
    return
  }
  query.value.targetPoint = point
  // datetime-local 输入框不接受带秒/时区的完整 ISO 串，截到分钟。
  query.value.targetTime = moment.slice(0, 16)
  await reloadCandidates(1)
}

function toggleTimeEditor(row: EntryRow) {
  timeEditorId.value = timeEditorId.value === Number(row.id) ? null : Number(row.id)
}

async function correctBoundary(row: EntryRow) {
  const id = Number(row.id)
  const points = boundaryDrafts.value[id]?.split(/[,，]/).map((item) => item.trim()).filter(Boolean) ?? []
  if (!points.length) {
    actionError.value = '覆盖点位不能为空'
    return
  }
  const context: Record<string, unknown> = { 覆盖点位: points, 说明: '验证员在溯源工作台更正覆盖边界' }
  if (timeEditorId.value === id) {
    const time = boundaryTime.value[id]
    if (time?.start) context['覆盖开始时间'] = time.start
    if (time?.end) context['覆盖结束时间'] = time.end
  }
  actionError.value = ''
  const result = await runAction('model_simulation', id, '更正覆盖边界', context)
  if (!result.ok) {
    actionError.value = result.message
    return
  }
  timeEditorId.value = null
  await reloadAll()
}

onMounted(reloadAll)
</script>
