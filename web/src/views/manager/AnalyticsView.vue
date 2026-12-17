<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import dayjs from 'dayjs'
import type { Dayjs } from 'dayjs'
import { InfoCircleOutlined, FileTextOutlined, ArrowUpOutlined, ArrowDownOutlined, ExportOutlined } from '@ant-design/icons-vue'
import { DEPT_OPTIONS, type V1Desk } from '@/api/v1'
import { generateReport, getOverview, metricLabels, number, sourceLabels, statusLabels, timeText } from '@/api/analytics'
import type { Category, EvidenceLink, MetricKey, Overview, OverviewQuery, Report, Source } from '@/api/analytics'
import AnalyticsAlerts from '@/components/manager/AnalyticsAlerts.vue'
import AnalyticsEvidence from '@/components/manager/AnalyticsEvidence.vue'
import AnalyticsTrend from '@/components/manager/AnalyticsTrend.vue'

const props = defineProps<{ desk: V1Desk | null }>()
const query = ref<OverviewQuery>({source:'all'})
const activePeriod = ref<'week'|'archive'|'custom'>('week')
const overview = ref<Overview|null>(null)
const busy = ref(false), error = ref('')
const report = ref<Report|null>(null), reportBusy=ref(false), reportError=ref(''), reportExpired=ref(false)
const link = ref<EvidenceLink>({metric:'tickets',label:'全部工单'})
const evidence = ref<InstanceType<typeof AnalyticsEvidence>|null>(null)
const dataRange = ref<[Dayjs, Dayjs] | null>(null)
const measure = ref<'orders'|'guests'>('orders')
const metricKeys: MetricKey[] = ['requests','tickets','delivered_pct','response_minutes','timeouts']
// 指标语义：交付占比越高越好；超时、响应时长越低越好；请求/工单为中性。
const metricGoodWhen: Record<MetricKey, 'up'|'down'|'neutral'> = {
  requests:'neutral', tickets:'neutral', delivered_pct:'up', response_minutes:'down', timeouts:'down',
}
const sources = [{value:'all',label:'全部来源'},{value:'archive',label:'历史包'},{value:'live',label:'运行新增'}]
const deptOptions = [{value:'',label:'全部部门'}, ...DEPT_OPTIONS]
let seq=0, reportSeq=0

async function load() {
  if (props.desk?.actor.role !== 'manager') return
  const current = ++seq
  ++reportSeq
  reportExpired.value = Boolean(report.value) || reportBusy.value || reportExpired.value
  reportBusy.value=false; report.value=null; reportError.value=''
  error.value=''; busy.value=true
  try {
    const result=await getOverview(query.value)
    if(current !== seq) return
    // The provider may become unavailable between selecting a tag and refreshing.
    // Keep the next query aligned with the server without starting another load.
    query.value.profile_tag_id = result.filters.profile_tag_id || undefined
    overview.value=result
    dataRange.value=[dayjs(result.filters.start),dayjs(result.filters.end)]
    link.value={metric:'tickets',label:'全部工单'}
  } catch (e) {
    if(current===seq){overview.value=null;error.value=(e as Error).message}
  } finally { if(current===seq) busy.value=false }
}
watch([() => props.desk, query], load, {immediate:true})
function update(filters:Partial<OverviewQuery>) { query.value={...query.value,...filters} }
function preset(period:'week'|'archive') {
  activePeriod.value=period
  update({period:period==='archive'?'archive':undefined, source:period==='archive'?'archive':'all', start:undefined,end:undefined})
}
function rangeChanged(value: [Dayjs, Dayjs] | null) {
  if (!value?.[0] || !value[1]) return
  activePeriod.value='custom'
  update({period:undefined,start:value[0].format('YYYY-MM-DD'),end:value[1].format('YYYY-MM-DD')})
}
function sourceChanged(source:Source) {
  if (activePeriod.value==='archive' && dataRange.value) {
    activePeriod.value='custom'
    update({source,period:undefined,start:dataRange.value[0].format('YYYY-MM-DD'), end:dataRange.value[1].format('YYYY-MM-DD')})
  } else update({source})
}
async function inspect(target:EvidenceLink) {
  link.value=target
  await nextTick()
  evidence.value?.scroll()
}
function compare(key:MetricKey) {
  const metric=overview.value?.metrics[key]
  if (!metric || metric.value == null || metric.previous == null) return '上期无可比数据'
  const delta=metric.value-metric.previous
  if (Math.abs(delta)<.005) return '与上期持平'
  return '较上期 '+(delta>0?'增加 ':'减少 ')+number(Math.abs(delta))+(key==='delivered_pct'?' 个百分点':' '+metric.unit)
}
/** 涨跌方向：相对上期，用于箭头与语义配色。 */
function trendOf(key:MetricKey): 'up'|'down'|'flat' {
  const m=overview.value?.metrics[key]
  if (!m || m.value==null || m.previous==null) return 'flat'
  const d=m.value-m.previous
  return Math.abs(d)<.005 ? 'flat' : d>0 ? 'up' : 'down'
}
/** 语义色：指标朝"好"的方向变化为绿，朝"坏"为红，中性为灰。 */
function trendClass(key:MetricKey): string {
  const t=trendOf(key)
  if (t==='flat') return 'trend-flat'
  const goodWhen=metricGoodWhen[key]
  if (goodWhen==='neutral') return 'trend-neutral'
  const isGood=(t===goodWhen)
  return isGood ? 'trend-good' : 'trend-bad'
}
/** 当前值是否触发告警（高亮该指标卡）。 */
function isAlert(key:MetricKey): boolean {
  if (key==='timeouts') return (overview.value?.metrics.timeouts.value ?? 0) > 0
  if (key==='delivered_pct') {
    const v=overview.value?.metrics.delivered_pct.value
    return v!=null && v<80
  }
  return false
}
const profiles=computed(()=>overview.value?.profile)
const activeTagId=computed(()=>overview.value?.filters.profile_tag_id)
const optionsForProfiles=computed(()=>[{value:'',label:'全店住客'},...(profiles.value?.tags ?? []).map(p=>({value:p.id,label:p.label}))])
const categoryRows = computed(() => {
  const primary = overview.value?.categories ?? [], baseline = activeTagId.value ? overview.value?.baseline_categories ?? [] : []
  const keys = new Set([...primary.map(row=>row.key),...baseline.map(row=>row.key)])
  return Array.from(keys, key => {
    const group=primary.find(c=>c.key===key), base=baseline.find(c=>c.key===key)
    return {key,label:group?.label || base?.label || key,group,base}
  }).sort((a,b)=>amount(b.group)-amount(a.group) || a.label.localeCompare(b.label,'zh-CN'))
})
function amount(c?:Category) {return (measure.value==='orders'?c?.count:c?.guests) ?? 0}
function share(c?:Category, group = true) {
  if (c) return measure.value === 'orders' ? c.share : c.guest_share
  if (measure.value === 'orders') {
    const categories = group ? overview.value?.categories : overview.value?.baseline_categories
    return categories?.some(row => row.count > 0) ? 0 : null
  }
  const guests = group && activeTagId.value ? profiles.value?.group_guests : profiles.value?.total_guests
  return guests ? 0 : null
}
function percent(n: number | null) { return n == null ? '—' : number(n)+'%' }
const chosenTag = computed(() => profiles.value?.tags.find(tag => tag.id === activeTagId.value))
const reportPossible = computed(()=>Boolean(overview.value?.metrics.tickets.value || overview.value?.metrics.requests.value))
async function makeReport() {
  if (!overview.value || reportBusy.value || busy.value) return
  const current=++reportSeq
  reportBusy.value=true;reportError.value=''
  try {
    const result=await generateReport(overview.value.snapshot_id)
    if(current===reportSeq){report.value=result;reportExpired.value=false}
  } catch(e) {if(current===reportSeq)reportError.value=(e as Error).message}
  finally {if(current===reportSeq)reportBusy.value=false}
}
/** 把本期简报导出为 Markdown，便于经理转发或留档。 */
function exportReport() {
  if (!report.value || !overview.value) return
  const r=report.value, o=overview.value
  const lines: string[] = [
    '# 酒店运营简报',
    '',
    `- 统计范围：${o.filters.start} ~ ${o.filters.end}（${sourceLabels[o.filters.source]}）`,
    `- 统计截至：${timeText(o.as_of)}`,
    `- 生成方式：${r.mode==='ai'?'AI 分析':'统计摘要'}${r.model?`（${r.model}）`:''}`,
    '',
    '## 关键指标',
    '',
    '| 指标 | 本期 | 上期 |',
    '|---|---:|---:|',
    ...metricKeys.map(k=>{
      const m=o.metrics[k]
      return `| ${metricLabels[k]} | ${number(m.value)}${m.unit} | ${m.previous==null?'—':number(m.previous)+m.unit} |`
    }),
    '',
    '## 运营发现与建议',
    '',
  ]
  r.findings.forEach((f,i)=>{
    lines.push(`### ${i+1}. ${f.observation}`, '', f.interpretation, '', `**建议：** ${f.recommendation}`, '')
    if (f.evidence?.length) lines.push(`依据：${f.evidence.map(e=>e.label).join('、')}`, '')
  })
  if (r.notice) lines.push(`> ${r.notice}`, '')
  const blob=new Blob([lines.join('\n')],{type:'text/markdown;charset=utf-8'})
  const url=URL.createObjectURL(blob)
  const a=document.createElement('a')
  a.href=url
  a.download=`运营简报_${o.filters.end}.md`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <main class="analytics">
    <header class="page-heading"><h1>运营分析</h1>
      <span v-if="overview">统计截至 {{ timeText(overview.as_of) }}（北京时间）</span>
    </header>
    <section class="surface filters" aria-label="看板筛选">
      <label>统计周期<a-range-picker aria-label="统计周期" :value="dataRange" :allow-clear="false" @change="rangeChanged" /></label>
      <div class="presets"><button :class="{selected: activePeriod==='week'}" @click="preset('week')">近 7 天</button><button :class="{selected:activePeriod==='archive'}" @click="preset('archive')">数据包全周期</button></div>
      <label>数据来源<a-select :value="query.source" :options="sources" @change="sourceChanged" /></label>
      <label>归属部门<a-select :value="query.dept||''" :options="deptOptions" @change="(dept:string)=>update({dept})" /></label>
    </section>
    <a-alert v-if="error" type="error" :message="error" show-icon><template #action><a-button size="small" @click="load">重试</a-button></template></a-alert>
    <a-spin :spinning="busy" :delay="120">
      <div v-if="overview" class="panels">
        <AnalyticsAlerts :overview="overview" @inspect="inspect" />
        <div class="metric-grid">
          <section v-for="key in metricKeys" :key="key" class="surface metric" :class="{lead:key==='tickets', 'is-alert':isAlert(key)}">
            <header><h2>{{ key==='requests' && query.dept?'全店住客请求数':metricLabels[key] }}</h2>
              <a-popover trigger="click" placement="bottom"><template #content>
                <div class="definition"><strong>{{metricLabels[key]}} · 指标口径</strong><p>{{overview.metrics[key].definition}}</p>
                  <p>数据来源：{{sourceLabels[overview.filters.source]}}。{{key==='requests'?'按请求编号去重。':'按工单编号去重。'}}</p>
                  <p v-if="key==='delivered_pct'">已交付 {{number(overview.metrics[key].numerator)}} 单 / 全部 {{number(overview.metrics[key].denominator)}} 单。</p>
                  <p v-if="key==='response_minutes'">有效样本 {{number(overview.metrics[key].numerator)}} / {{number(overview.metrics[key].denominator)}} 单。</p>
                </div></template><button class="info" :aria-label="metricLabels[key]+'口径'"><InfoCircleOutlined /></button></a-popover>
            </header>
            <button class="metric-number" :aria-label="'查看'+metricLabels[key]+'明细'" @click="inspect({metric:key,label:metricLabels[key]})">
              {{number(overview.metrics[key].value)}}<small>{{overview.metrics[key].unit}}</small>
            </button>
            <span class="delta" :class="trendClass(key)">
              <ArrowUpOutlined v-if="trendOf(key)==='up'" />
              <ArrowDownOutlined v-else-if="trendOf(key)==='down'" />
              {{compare(key)}}
            </span>
          </section>
        </div>

        <a-alert v-if="!reportPossible" show-icon type="info" message="当前筛选范围暂无服务记录。可切换日期或查看数据包全周期。" />
        <div class="charts">
          <section class="surface block">
            <header class="section-head"><h2>服务需求分布</h2>
              <label class="sr-only" for="operations-profile-tag">画像标签</label>
              <a-select id="operations-profile-tag" size="small" :options="optionsForProfiles" :value="activeTagId||''"
                :disabled="profiles?.status!=='available'"
                @change="(id:string)=>update({profile_tag_id:id})" /></header>
            <div class="section-options"><a-radio-group v-model:value="measure" size="small"><a-radio-button value="orders">工单构成</a-radio-button><a-radio-button value="guests">住客占比</a-radio-button></a-radio-group></div>
            <p class="muted" v-if="profiles?.status==='available'">画像覆盖 {{percent(profiles.coverage)}}（{{number(profiles.matched_guests)}} / {{number(profiles.total_guests)}} 位住客）<template v-if="activeTagId"> · 本组 {{number(profiles.group_guests)}} 位</template></p>
            <p class="muted" v-else>{{profiles?.reason || '画像数据暂不可用，当前展示全店统计。'}}</p>
            <p class="muted" v-if="chosenTag?.definition">{{chosenTag.label}}：{{chosenTag.definition}}</p>
            <p class="muted" v-if="chosenTag?.behavior_derived">该标签由服务行为推导，仅用于描述已发生的服务。</p>
            <p class="muted" v-if="measure==='guests'">分母为同期有服务请求的去重住客数。</p>
            <p class="muted" v-else>占比按筛选范围内的工单总数计算。</p>
            <div v-if="categoryRows.length" class="category-list">
              <button v-for="row in categoryRows" :key="row.key" class="category" @click="inspect({metric:'tickets',category:row.key,label:row.label+' · 工单明细'})">
                <span>{{row.label}}</span><div class="bar-col">
                  <div class="track"><i :style="{width:(share(row.group) ?? 0)+'%'}"></i></div>
                  <div v-if="activeTagId" class="track baseline"><i :style="{width:(share(row.base,false) ?? 0)+'%'}"></i></div>
                </div><strong>{{number(amount(row.group))}}{{measure==='orders'?' 单':' 人'}}</strong><span class="share">{{percent(share(row.group))}}<template v-if="activeTagId"> / {{percent(share(row.base,false))}}</template></span>
              </button>
            </div>
            <a-empty v-else description="暂无工单分布" />
            <p v-if="activeTagId" class="muted">蓝色为选定画像组，灰色为全店同期基准。</p>
            <div v-if="overview.unfulfilled.length" class="unfulfilled"><strong>未建单请求</strong><span v-for="item in overview.unfulfilled" :key="item.key">{{statusLabels[item.key]||item.key}} {{number(item.count)}}</span></div>
          </section>

          <AnalyticsTrend class="surface block" :points="overview.trend" :start="overview.filters.start" :end="overview.filters.end" @select="inspect" />
        </div>
        <section class="surface block">
          <header class="section-head"><h2>部门处理与响应</h2><button class="text-btn" @click="inspect({metric:'timeouts',label:'曾超时工单'})">查看曾超时工单</button></header>
          <div class="table-wrap">
            <table><thead><tr><th>当前归属部门</th><th>工单量</th><th>当前状态分布</th><th>曾超时</th><th>首次响应中位数</th><th>有效样本</th></tr></thead>
              <tbody><tr v-for="d in overview.departments" :key="d.key">
                <td><button class="text-btn" @click="inspect({metric:'tickets',dept:d.key,label:d.label+' · 工单'})">{{d.label}}</button></td>
                <td>{{number(d.count)}}</td><td><span v-for="(n,state) in d.statuses" :key="state" class="state">{{statusLabels[state]||state}} {{n}}</span></td>
                <td><button class="text-btn" @click="inspect({metric:'timeouts',dept:d.key,label:d.label+' · 曾超时'})">{{number(d.timeouts)}}</button></td>
                <td>{{number(d.response_minutes)}}<small v-if="d.response_minutes!=null"> 分钟</small></td><td>{{number(d.response_samples)}} / {{number(d.count)}}</td>
              </tr></tbody>
            </table>
            <div v-if="!overview.departments.length" class="empty">暂无部门工单</div>
          </div>
          <details class="quality"><summary>数据完整性与耗时样本</summary>
            <p>缺少可归期时间：请求 {{number(overview.data_quality.missing_request_time)}} 条，工单 {{number(overview.data_quality.missing_ticket_time)}} 张。</p>
            <p v-for="(n,reason) in overview.data_quality.response_exclusions" :key="reason">{{reason}}：{{n}} 单</p>
          </details>
        </section>

        <AnalyticsEvidence ref="evidence" class="surface block" :overview="overview" :link="link" />
        <section class="surface block">
          <header class="section-head"><h2><FileTextOutlined class="report-icon" />运营简报</h2>
            <div class="report-actions">
              <a-button v-if="report" :icon="undefined" @click="exportReport"><ExportOutlined /> 导出 Markdown</a-button>
              <a-button type="primary" :loading="reportBusy" :disabled="!reportPossible || busy" @click="makeReport">{{report?'重新生成':'生成本期简报'}}</a-button>
            </div>
          </header>
          <a-alert v-if="reportError" type="error" show-icon :message="reportError" />
          <template v-if="report"><p class="muted"><b>{{report.mode==='ai'?'AI 分析':'统计摘要'}}</b> · {{timeText(report.generated_at)}} <template v-if="report.model"> · {{report.model}}</template></p>
            <p v-if="report.notice" class="muted">{{report.notice}}</p>
            <article v-for="(finding,i) in report.findings" :key="i" class="finding">
              <h3>{{finding.observation}}</h3><p>{{finding.interpretation}}</p><p><strong>建议：</strong>{{finding.recommendation}}</p>
              <div class="refs"><button v-for="ref in finding.evidence" :key="ref.metric+ref.label" class="ref-btn" @click="inspect(ref)">{{ref.label}} ↗</button></div>
            </article>
          </template>
          <p v-else class="muted">{{reportExpired?'统计范围或数据已更新，请重新生成简报。':'按当前筛选生成运营发现与核查建议，可从报告引用查看数据依据。'}}</p>
        </section>
      </div>
      <div v-else-if="busy" class="loading-space"></div>
    </a-spin>
  </main>
</template>
<style scoped>
.analytics{max-width:1420px;margin:0 auto;color:#182639;min-width:0;font-variant-numeric:tabular-nums}
.page-heading,.section-head,.metric header{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.page-heading{margin-bottom:18px}.page-heading h1{font-size:clamp(24px,2.4vw,34px);font-weight:650;letter-spacing:-.035em;margin:0}.page-heading span,.muted,.delta{color:#53657a;font-size:12px}
.surface{background:white;border:1px solid #dbe4ee;border-radius:12px;box-shadow:0 3px 12px #18294c08}.filters{display:flex;flex-wrap:wrap;align-items:end;gap:12px;padding:15px 18px;margin-bottom:14px}.filters label{display:grid;gap:5px;font-size:12px;color:#4a5a70}.filters .ant-select{min-width:112px}.presets{display:flex;gap:4px}
.presets button,.ref-btn{border:1px solid #d9e2ed;border-radius:6px;background:white;color:#42516a;padding:5px 9px;font:inherit;font-size:12px;cursor:pointer}
.presets .selected,.ref-btn{background:#edf3ff;color:#214baf;border-color:#bfd0f5}
.panels{display:grid;gap:14px}.metric-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px}.metric{padding:16px 18px}.metric h2{font-size:13px;color:#43536a;margin:0;font-weight:600}.metric.lead{background:#f0f5ff;border-color:#b7cdfa}
.metric.is-alert{background:#fff5f3;border-color:#f0b4ad}
.metric.is-alert .metric-number{color:#b4341c}
.delta.trend-good{color:#389e0d}.delta.trend-bad{color:#cf1322}.delta.trend-neutral{color:#53657a}.delta.trend-flat{color:#8a97a6}
.report-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.info,.metric-number,.text-btn,.category{border:0;background:none;font:inherit;cursor:pointer;color:inherit;padding:0}.info{color:#526780}.metric-number{display:block;font-weight:660;font-size:clamp(28px,3vw,42px);line-height:1.4;text-align:left;color:#162b52}.metric-number:hover,.text-btn:hover{text-decoration:underline}.metric-number small{font-size:13px;font-weight:500;margin-left:5px}.delta{display:block}
.charts{display:grid;grid-template-columns:1fr 1.1fr;align-items:stretch;gap:14px}.block{padding:18px 20px;min-width:0}.section-head{margin-bottom:12px}.section-head h2{margin:0;font-size:17px;font-weight:650}.section-head .ant-select{min-width:115px}.section-options{margin-bottom:6px}.muted{margin:6px 0}.category-list{margin:12px 0}.category{width:100%;display:grid;grid-template-columns:minmax(72px,1fr) minmax(40px,1.7fr) auto auto;align-items:center;gap:9px;padding:5px 0;text-align:left;font-size:13px}.category:hover{background:#f4f7fd}.track{height:7px;background:#eaf0f8;border-radius:3px;overflow:hidden}.track i{display:block;height:100%;background:#3a70d2;border-radius:3px}.track.baseline{margin-top:3px}.track.baseline i{background:#7e90aa}.share{font-size:11px;color:#4f6176;text-align:right}.unfulfilled,.refs{display:flex;flex-wrap:wrap;gap:8px;font-size:12px}.unfulfilled{padding-top:10px;border-top:1px solid #e5ebf2}
.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;text-align:left;font-size:13px}td,th{padding:10px;border-bottom:1px solid #e5ebf3}th{white-space:nowrap;color:#465873;background:#f4f7fb;font-weight:600}.state{display:inline-block;margin:0 6px 3px 0;white-space:nowrap}.text-btn{color:#1d4ed8;font-weight:550}.quality{font-size:12px;color:#516279;margin-top:12px}.quality summary{cursor:pointer}.quality p{margin:4px 0}.empty{padding:24px;text-align:center;color:#68788b}
.report-icon{color:#315eb5;margin-right:8px}.finding{margin:14px 0 0;padding:10px 14px;border-left:3px solid #b7cdf7;background:#f7f9fd}.finding h3{font-size:15px;margin:0 0 6px}.finding p{margin:5px 0}.refs{margin-top:8px}.definition{max-width:300px}.definition p{margin:6px 0}.loading-space{height:180px}
@media(max-width:1150px){.charts{grid-template-columns:1fr}.metric-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:760px){.metric-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
@media(max-width:600px){.block,.metric,.filters{padding:12px}.metric-grid,.panels{gap:8px}.category{gap:6px}.filters .ant-picker{max-width:100%}.metric h2{font-size:12px}}
</style>
