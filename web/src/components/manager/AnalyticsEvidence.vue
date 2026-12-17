<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { getEvidence, number, sourceLabels, statusLabels, timeText } from '@/api/analytics'
import type { EvidenceLink, EvidencePage, Overview } from '@/api/analytics'
import { ApiError, DEPT_OPTIONS } from '@/api/v1'
import TicketDetailDrawer from './TicketDetailDrawer.vue'

const props = defineProps<{ overview: Overview; link: EvidenceLink }>()
const el = ref<HTMLElement|null>(null)
const page = ref(1)
const data = ref<EvidencePage|null>(null)
const busy = ref(false), error = ref('')
const snapshotExpired = ref(false)
const open = ref(false), ticket = ref('')
let request = 0
const departments = Object.fromEntries(DEPT_OPTIONS.map(d => [d.value,d.label]))
const categories = computed(() => Object.fromEntries(props.overview.categories.map(c => [c.key,c.label])))
const isRequest = computed(() => props.link.metric === 'requests')

async function fetchPage() {
  const seq = ++request
  busy.value = true; error.value=''; data.value = null; snapshotExpired.value=false
  try {
    const result = await getEvidence(props.overview.snapshot_id,props.link,page.value)
    if (seq === request) data.value = result
  } catch (e) {
    if (seq!==request) return
    if (e instanceof ApiError && e.status===410) {
      // 快照被淘汰/刷新：不自动重试（避免循环），提示用户重新点选指标。
      snapshotExpired.value=true
      error.value='统计快照已更新，请重新点选上方指标或筛选条件查看明细。'
    } else error.value=(e as Error).message
  }
  finally { if (seq===request) busy.value=false }
}
watch(() => [props.overview.snapshot_id,props.link], () => {page.value=1;void fetchPage()}, {immediate:true})
function changePage(next: number) {page.value = next; void fetchPage()}
function show(id: string) {ticket.value=id;open.value=true}
defineExpose({scroll: () => el.value?.scrollIntoView({behavior:'smooth',block:'start'})})
</script>

<template>
  <section class="evidence" ref="el" aria-labelledby="evidence-title">
    <div class="head"><div><h2 id="evidence-title">指标明细</h2><div class="scope">{{ link.label }}</div></div>
      <span v-if="data">共 {{ number(data.total) }} 条</span></div>
    <a-alert v-if="error" type="error" :message="error" show-icon>
      <template v-if="!snapshotExpired" #action><a-button size="small" @click="fetchPage">重试</a-button></template>
    </a-alert>
    <a-spin :spinning="busy"><div class="table-wrap">
      <table><thead><tr><th>{{ isRequest?'请求编号':'工单号' }}</th><th>{{ isRequest?'提交时间':'建单时间' }}（北京时间）</th>
        <th v-if="!isRequest">服务类别</th><th v-if="!isRequest">部门</th><th>{{isRequest?'处理结果':'当前状态'}}</th><th>数据来源</th>
        <th v-if="isRequest">关联工单</th><th v-else>首次接单耗时</th></tr></thead>
        <tbody><tr v-for="r in data?.items ?? []" :key="r.id">
          <td><span v-if="isRequest">{{r.id}}</span><button v-else class="id" @click="show(r.id)">{{r.id}}</button></td><td>{{ timeText(r.at) }}</td>
          <td v-if="!isRequest">{{categories[r.category || ''] || r.category || '—'}}</td><td v-if="!isRequest">{{departments[r.dept || ''] || r.dept || '—'}}</td>
          <td>{{statusLabels[r.status] || r.status || '—'}}</td><td>{{sourceLabels[r.source] || r.source}}</td>
          <td v-if="isRequest"><button v-for="id in r.ticket_ids" :key="id" class="id" @click="show(id)">{{ id }}</button><span v-if="!r.ticket_ids?.length">—</span></td>
          <td v-else>{{r.response_minutes == null ? '—' : number(r.response_minutes)+' 分钟'}}</td>
        </tr></tbody></table>
      <div v-if="!busy && !error && !data?.items.length" class="quiet">此筛选范围暂无明细</div>
    </div></a-spin>
    <a-pagination v-if="data && data.total>data.page_size" size="small" :current="page" :total="data.total" :page-size="data.page_size" :show-size-changer="false" @change="changePage" />
    <TicketDetailDrawer v-model:open="open" :ticket-id="ticket" />
  </section>
</template>
<style scoped>
.evidence{scroll-margin-top:72px}.head{display:flex;justify-content:space-between;align-items:center;gap:14px;margin-bottom:12px}h2{font-size:17px;margin:0;font-weight:650}.scope,.head>span,.quiet{color:#526179;font-size:13px}.scope{margin-top:3px}.quiet{text-align:center;padding:28px}
.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px;white-space:nowrap}th,td{text-align:left;padding:9px 10px;border-bottom:1px solid #e5ebf3}th{background:#f3f6fb;color:#485973;font-weight:600}.id{border:0;color:#1d4ed8;background:none;font:inherit;cursor:pointer;padding:0;margin-right:6px}.id:hover{text-decoration:underline}.ant-pagination{margin-top:14px}
</style>
