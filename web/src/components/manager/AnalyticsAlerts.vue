<script setup lang="ts">
/**
 * 运营预警中心：把散落在指标与部门表里的异常信号聚合成"现在该关注什么"。
 * 每条预警可下钻查看明细，或跳转到待协调页直接处理，形成 发现→定位→行动 闭环。
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { AlertOutlined, ClockCircleOutlined, ExclamationCircleOutlined, ArrowRightOutlined } from '@ant-design/icons-vue'
import type { EvidenceLink, Overview } from '@/api/analytics'
import { number, statusLabels } from '@/api/analytics'

const props = defineProps<{ overview: Overview }>()
const emit = defineEmits<{ (e: 'inspect', link: EvidenceLink): void }>()
const router = useRouter()

type AlertLevel = 'critical' | 'warning' | 'normal'
type AlertItem = {
  key: string
  label: string
  count: number
  level: AlertLevel
  hint: string
  link: EvidenceLink | null // 可精确下钻的链接；null 表示只能跳协调页处理
  action?: boolean // 是否提供"去处理"跳转
}

function levelFor(count: number, warnAt = 1, criticalAt = 3): AlertLevel {
  if (count >= criticalAt) return 'critical'
  if (count >= warnAt) return 'warning'
  return 'normal'
}

const alerts = computed<AlertItem[]>(() => {
  const o = props.overview
  const departments = o.departments ?? []
  const sumStatus = (state: string) =>
    departments.reduce((n, d) => n + (d.statuses?.[state] ?? 0), 0)

  const timeouts = o.metrics.timeouts?.value ?? sumStatus('timeout')
  const dispatched = sumStatus('dispatched')
  const rejected = sumStatus('rejected')
  // 纯问答(answered)本就不需要建单，不算异常；只统计"卡住"的请求。
  const STUCK_KINDS = new Set(['no_answer', 'handoff', 'clarify', 'destination'])
  const stuckRows = (o.unfulfilled ?? []).filter((row) => STUCK_KINDS.has(row.key))
  const unfulfilled = stuckRows.reduce((n, row) => n + (row.count ?? 0), 0)
  const unfulfilledKinds = stuckRows
    .map((row) => statusLabels[row.key] ?? row.key)
    .filter(Boolean)
    .join('、')

  return [
    {
      key: 'timeouts', label: '曾超时工单', count: timeouts,
      level: levelFor(timeouts), hint: '有工单未在承诺响应时间内被接单',
      link: { metric: 'timeouts', label: '曾超时工单' }, action: true,
    },
    {
      key: 'rejected', label: '被拒绝工单', count: rejected,
      level: levelFor(rejected), hint: '员工拒绝承接，需要经理重新分派',
      link: null, action: true,
    },
    {
      key: 'dispatched', label: '待接单积压', count: dispatched,
      level: levelFor(dispatched, 3, 6), hint: '仍派在部门、等待员工接单',
      link: null, action: true,
    },
    {
      key: 'unfulfilled', label: '待跟进请求', count: unfulfilled,
      level: levelFor(unfulfilled, 3, 6),
      hint: unfulfilledKinds ? `含：${unfulfilledKinds}` : '资料不足或待确认的住客请求',
      link: { metric: 'requests', label: '待跟进请求' },
    },
  ]
})

const headline = computed(() => {
  const a = alerts.value
  const attention = a.filter((x) => x.level !== 'normal').length
  const critical = a.filter((x) => x.level === 'critical').length
  if (critical) return { text: `${critical} 项异常需要立即处理`, level: 'critical' as AlertLevel }
  if (attention) return { text: `${attention} 项动态值得关注`, level: 'warning' as AlertLevel }
  return { text: '当前服务运转正常', level: 'normal' as AlertLevel }
})

function inspect(item: AlertItem) {
  if (item.link) emit('inspect', item.link)
  else goCoordination()
}
function goCoordination() {
  void router.push('/admin/coordination')
}
</script>

<template>
  <section class="alert-center" :class="`level-${headline.level}`" aria-label="运营预警中心">
    <div class="alert-head">
      <div class="alert-title">
        <AlertOutlined class="alert-icon" />
        <div>
          <h2>运营预警</h2>
          <p>{{ headline.text }}</p>
        </div>
      </div>
      <button class="coord-btn" @click="goCoordination">前往待协调 <ArrowRightOutlined /></button>
    </div>
    <div class="alert-grid">
      <div v-for="item in alerts" :key="item.key" class="alert-item" :class="`level-${item.level}`">
        <div class="alert-item-head">
          <span class="alert-label">
            <ExclamationCircleOutlined v-if="item.level === 'critical'" />
            <ClockCircleOutlined v-else-if="item.level === 'warning'" />
            {{ item.label }}
          </span>
          <strong class="alert-count">{{ number(item.count) }}</strong>
        </div>
        <p class="alert-hint" :title="item.hint">{{ item.hint }}</p>
        <div class="alert-actions">
          <button class="link-btn" @click="inspect(item)">查看明细</button>
          <button v-if="item.action && item.count" class="link-btn strong" @click="goCoordination">去处理</button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.alert-center {
  border-radius: 14px;
  border: 1px solid #e2e8f0;
  background: #fff;
  padding: 16px 18px;
  box-shadow: 0 3px 12px #18294c08;
}
.alert-center.level-critical { border-color: #f0b4ad; background: #fff8f7; }
.alert-center.level-warning { border-color: #f0d9a8; background: #fffcf5; }
.alert-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
.alert-title { display: flex; align-items: center; gap: 11px; }
.alert-icon { font-size: 20px; color: #d4380d; }
.alert-center.level-warning .alert-icon { color: #d48806; }
.alert-center.level-normal .alert-icon { color: #389e0d; }
.alert-title h2 { margin: 0; font-size: 16px; font-weight: 650; color: #1f2d3d; }
.alert-title p { margin: 2px 0 0; font-size: 12px; color: #5c6b7a; }
.coord-btn {
  border: 1px solid #d9e2ed; background: #fff; color: #315eb5;
  border-radius: 7px; padding: 6px 12px; font-size: 12px; cursor: pointer;
}
.coord-btn:hover { background: #f0f5ff; }
.alert-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
.alert-item { border: 1px solid #e6ecf3; border-radius: 10px; background: #fff; padding: 12px 14px; min-width: 0; }
.alert-item.level-critical { border-color: #f3b8b1; background: #fff4f2; }
.alert-item.level-warning { border-color: #f2dca8; background: #fffbf1; }
.alert-item.level-normal { opacity: 0.72; }
.alert-item-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.alert-label { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; color: #33445c; font-weight: 600; }
.alert-count { font-size: 20px; font-weight: 700; color: #1f2d3d; }
.alert-item.level-critical .alert-count, .alert-item.level-critical .alert-label { color: #c1341a; }
.alert-item.level-warning .alert-count { color: #b8730a; }
.alert-hint { margin: 6px 0 10px; font-size: 11px; line-height: 1.5; color: #6b7a8c; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.alert-actions { display: flex; gap: 10px; }
.link-btn { border: 0; background: none; padding: 0; font-size: 12px; color: #4a5b70; cursor: pointer; }
.link-btn:hover { text-decoration: underline; }
.link-btn.strong { color: #c1341a; font-weight: 600; }
@media (max-width: 1150px) { .alert-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 600px) { .alert-grid { grid-template-columns: 1fr; } .alert-center { padding: 12px; } }
</style>
