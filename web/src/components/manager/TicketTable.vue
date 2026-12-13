<script setup lang="ts">
import { computed } from 'vue'
import type { V1Ticket } from '@/api/v1'
import { canReassignTicket, formatTicketTime, priorityColor } from '@/composables/useManagerDesk'
import { statusTagColor } from '@/utils/ticketGroups'

const props = withDefaults(
  defineProps<{
    tickets: V1Ticket[]
    paginated?: boolean
    pageSize?: number
    showSizeChanger?: boolean
    scrollX?: number
    emptyDescription?: string
  }>(),
  {
    paginated: true,
    pageSize: 10,
    showSizeChanger: true,
    scrollX: 1040,
    emptyDescription: '暂无工单',
  },
)

const emit = defineEmits<{
  (e: 'detail', ticket: V1Ticket): void
  (e: 'reassign', id: string): void
  (e: 'action', payload: { ticket: V1Ticket; action: string }): void
}>()

const pagination = computed(() =>
  props.paginated
    ? {
        pageSize: props.pageSize,
        showSizeChanger: props.showSizeChanger,
        pageSizeOptions: ['10', '20', '50'],
      }
    : false,
)
</script>

<template>
  <a-table
    :data-source="tickets"
    row-key="id"
    size="middle"
    bordered
    :pagination="pagination"
    :scroll="{ x: scrollX }"
  >
    <template #emptyText>
      <a-empty :description="emptyDescription">
        <slot name="emptyExtra" />
      </a-empty>
    </template>

    <a-table-column title="工单号" data-index="id" key="id" :width="132" />
    <a-table-column title="建单时间" key="at" :width="108">
      <template #default="{ record }">{{ formatTicketTime(record.created_at) }}</template>
    </a-table-column>
    <a-table-column title="描述" data-index="description" key="desc" ellipsis />
    <a-table-column title="房号" data-index="room" key="room" :width="72" align="center" />
    <a-table-column title="部门" data-index="dept_name" key="dept" :width="80" />
    <a-table-column title="执行人" key="assignee" :width="96">
      <template #default="{ record }">{{ record.assignee_name || '—' }}</template>
    </a-table-column>
    <a-table-column title="状态" key="status" :width="124">
      <template #default="{ record }">
        <a-tag :color="statusTagColor(record)">{{ record.status_label }}</a-tag>
      </template>
    </a-table-column>
    <a-table-column title="优先级" key="pri" :width="76" align="center">
      <template #default="{ record }">
        <a-tag :color="priorityColor(record.priority)">
          {{ record.priority === 'urgent' ? '紧急' : '普通' }}
        </a-tag>
      </template>
    </a-table-column>
    <a-table-column title="标记" key="alert" :width="108" ellipsis>
      <template #default="{ record }">
        <a-tooltip v-if="record.alert" :title="record.alert">
          <span>{{ record.alert }}</span>
        </a-tooltip>
        <span v-else>—</span>
      </template>
    </a-table-column>
    <a-table-column title="操作" key="actions" :width="220" fixed="right">
      <template #default="{ record }">
        <a-space :size="4" wrap>
          <a-button
            v-for="act in record.actions || []"
            :key="act"
            :type="act === '交付' || act === '确认' ? 'primary' : 'link'"
            :ghost="act === '交付' || act === '确认'"
            size="small"
            @click="emit('action', { ticket: record, action: act })"
          >
            {{ act }}
          </a-button>
          <a-button type="link" size="small" @click="emit('detail', record)">详情</a-button>
          <a-button
            v-if="canReassignTicket(record)"
            type="primary"
            ghost
            size="small"
            @click="emit('reassign', record.id)"
          >
            改派
          </a-button>
        </a-space>
      </template>
    </a-table-column>
  </a-table>
</template>
