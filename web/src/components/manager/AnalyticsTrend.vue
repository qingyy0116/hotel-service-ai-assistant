<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import type { EvidenceLink, TrendPoint } from '@/api/analytics'

const props = defineProps<{ points: TrendPoint[]; start: string; end: string }>()
const emit = defineEmits<{ select: [link: EvidenceLink] }>()
const canvas = ref<HTMLCanvasElement | null>(null)
const chart = ref<HTMLElement | null>(null)
const hover = ref<number | null>(null)
const chosen = ref('')
let observer: ResizeObserver | undefined
const left = 34, right = 12, top = 12, height = 210, bottom = 26
const dayMs = 86400000
const series = computed(() => {
  const byDay = new Map(props.points.map(p => [p.date, p]))
  const result: TrendPoint[] = []
  for (let day = Date.parse(props.start); day <= Date.parse(props.end); day += dayMs) {
    const date = new Date(day).toISOString().slice(0, 10)
    result.push(byDay.get(date) ?? { date, requests: 0, tickets: 0 })
  }
  return result
})
const focused = computed(() => hover.value == null ? series.value.find(p => p.date === chosen.value) : series.value[hover.value])
function draw() {
  const el = canvas.value, width = chart.value?.clientWidth
  const ctx = el?.getContext('2d')
  if (!ctx || !el || !width || !series.value.length) return
  const ratio = window.devicePixelRatio || 1
  el.width = width * ratio; el.height = height * ratio
  ctx.scale(ratio, ratio)
  const data = series.value
  const maximum = Math.max(2, ...data.map(p => Math.max(p.tickets, p.requests)))
  const upper = Math.ceil(maximum / 2) * 2
  const plotWidth = width - left - right
  const y = (n: number) => top + (height - top - bottom) * (1 - n / upper)
  const x = (i: number) => left + (data.length > 1 ? i / (data.length - 1) : .5) * plotWidth
  ctx.lineWidth = 1; ctx.font = '11px "Segoe UI", sans-serif'
  for (const tick of [0, upper / 2, upper]) {
    ctx.strokeStyle = '#dce4ed'; ctx.setLineDash([3, 4]); ctx.beginPath()
    ctx.moveTo(left, y(tick)); ctx.lineTo(width - right, y(tick)); ctx.stroke()
    ctx.fillStyle = '#526179'; ctx.textAlign = 'right'; ctx.fillText(String(tick), left - 8, y(tick) + 3)
  }
  const active = focused.value && data.findIndex(p => p.date === focused.value!.date)
  if (active != null && active >= 0) {
    ctx.strokeStyle = '#64748b'; ctx.beginPath(); ctx.moveTo(x(active),top); ctx.lineTo(x(active),y(0)); ctx.stroke()
  }
  ctx.setLineDash([])
  for (const [key, color] of [['requests', '#234fc2'], ['tickets', '#128277']] as const) {
    ctx.beginPath(); ctx.lineWidth = 2; ctx.strokeStyle = color
    data.forEach((p, i) => i ? ctx.lineTo(x(i), y(p[key])) : ctx.moveTo(x(i), y(p[key])))
    ctx.stroke()
    data.forEach((p,i) => {
      if (data.length > 14 && i !== active) return
      ctx.beginPath(); ctx.fillStyle = color; ctx.arc(x(i), y(p[key]), 3, 0, Math.PI*2); ctx.fill()
    })
  }
  ctx.fillStyle = '#526179'; ctx.textAlign = 'left'; ctx.fillText(props.start, left, height - 3)
  if (data.length > 1) { ctx.textAlign = 'right'; ctx.fillText(props.end, width - right, height - 3) }
}
function move(e: PointerEvent | MouseEvent) {
  const box = canvas.value?.getBoundingClientRect()
  if (!box || !series.value.length) return
  const frac = Math.max(0, Math.min(1, (e.clientX - box.left - left) / (box.width-left-right)))
  hover.value = Math.round(frac * (series.value.length - 1))
}
function inspect(metric: 'requests' | 'tickets', date: string) {
  chosen.value = date
  emit('select', {metric, day:date, label:date + (metric === 'requests' ? ' · 住客请求' : ' · 工单')})
}
function selectPoint(event: MouseEvent) {
  move(event)
  if (focused.value) inspect('tickets', focused.value.date)
}
watch(series, () => { hover.value = null; chosen.value = '' })
watch([series, focused], draw, {flush:'post'})
onMounted(() => {
  if (chart.value) { observer = new ResizeObserver(draw); observer.observe(chart.value) }
  draw()
})
onUnmounted(() => observer?.disconnect())
</script>

<template>
  <section class="trend">
    <header><h2>每日服务趋势</h2><div class="legend"><span>住客请求</span><span>工单</span></div></header>
    <div class="plot" ref="chart">
      <canvas ref="canvas" role="img" :aria-label="start + '至' + end + '每日请求与工单数量折线图，下方可按日查询'"
        @pointermove="move" @pointerleave="hover=null" @click="selectPoint" />
    </div>
    <div class="trend-actions">
      <select aria-label="趋势日期" :value="chosen" @change="chosen = ($event.target as HTMLSelectElement).value">
        <option value="">选择日期</option><option v-for="p in series" :key="p.date" :value="p.date">{{ p.date }}</option>
      </select>
      <template v-if="focused">
        <button @click="inspect('requests',focused.date)">请求 {{ focused.requests }}</button>
        <button @click="inspect('tickets',focused.date)">工单 {{ focused.tickets }}</button>
        <small>{{ focused.date }}</small>
      </template>
    </div>
  </section>
</template>
<style scoped>
.trend {min-width:0}header,.legend,.trend-actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}header{justify-content:space-between}
h2{font-size:17px;margin:0;font-weight:650}.legend{font-size:12px;color:#42516a}.legend span::before{content:'';display:inline-block;width:16px;height:3px;background:#234fc2;vertical-align:middle;margin-right:5px}.legend span+span::before{background:#128277}
.plot{width:100%;margin:16px 0 8px}.plot canvas{display:block;width:100%;height:210px;cursor:crosshair}
.trend-actions{min-height:34px;font-size:12px;color:#526179}.trend-actions select,.trend-actions button{font:inherit;border:1px solid #d7e2ee;border-radius:6px;padding:4px 8px;background:white;color:#1e4290;cursor:pointer}
</style>
