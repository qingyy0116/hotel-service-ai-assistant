<script setup lang="ts">
import { ref, watch } from 'vue'
import { fetchTicketDetail, type V1TicketDetail } from '@/api/v1'

const props = defineProps<{ open: boolean; ticketId: string | null }>()
const emit = defineEmits<{ (e: 'update:open', v: boolean): void }>()

const loading = ref(false)
const detail = ref<V1TicketDetail | null>(null)

function formatAt(iso: string) {
  try {
    return new Date(iso).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' })
  } catch {
    return iso
  }
}

watch(
  () => [props.open, props.ticketId] as const,
  async ([open, id]) => {
    if (!open || !id) {
      detail.value = null
      return
    }
    loading.value = true
    try {
      detail.value = await fetchTicketDetail(id)
    } catch {
      detail.value = null
    } finally {
      loading.value = false
    }
  },
  { immediate: true },
)
</script>

<template>
  <a-drawer
    :open="open"
    :title="ticketId ? `工单 ${ticketId}` : '工单详情'"
    width="480"
    @close="emit('update:open', false)"
  >
    <a-spin :spinning="loading">
      <template v-if="detail">
        <a-descriptions size="small" :column="1" bordered>
          <a-descriptions-item label="描述">{{ detail.ticket.description }}</a-descriptions-item>
          <a-descriptions-item label="房号">{{ detail.ticket.room }} 房</a-descriptions-item>
          <a-descriptions-item label="部门">{{ detail.ticket.dept_name }}</a-descriptions-item>
          <a-descriptions-item label="建单时间">
            {{ detail.ticket.created_at ? formatAt(detail.ticket.created_at) : '—' }}
          </a-descriptions-item>
          <a-descriptions-item label="状态">{{ detail.ticket.status_label }}</a-descriptions-item>
          <a-descriptions-item v-if="detail.ticket.alert" label="标记">
            {{ detail.ticket.alert }}
          </a-descriptions-item>
        </a-descriptions>
        <h4 style="margin: 20px 0 12px">处理记录</h4>
        <a-timeline>
          <a-timeline-item v-for="(ev, i) in detail.events" :key="i">
            <div class="ev-title">{{ ev.actor_name }} · {{ ev.action }}</div>
            <div class="ev-time">{{ formatAt(ev.at) }}</div>
            <div v-if="ev.note" class="ev-note">{{ ev.note }}</div>
          </a-timeline-item>
        </a-timeline>
      </template>
      <a-empty v-else-if="!loading" description="无法加载工单" />
    </a-spin>
  </a-drawer>
</template>

<style scoped>
.ev-title {
  font-weight: 600;
}
.ev-time {
  font-size: 12px;
  color: var(--text-muted);
}
.ev-note {
  margin-top: 4px;
  color: #334155;
}
</style>