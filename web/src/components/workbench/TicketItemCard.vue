<script setup lang="ts">
/** 工作台工单卡片：住客与员工共用，操作按钮按后端下发的 actions 渲染。 */
import { ThunderboltOutlined } from '@ant-design/icons-vue'
import { statusTagColor } from '@/utils/ticketGroups'
import { DEPT_OPTIONS } from '@/api/v1'
import type { TicketView } from '@/api/desk'

defineProps<{
  ticket: TicketView
  role: string
  note: string
  deliveryNote: string
  reassignDept: string
  reassignNote: string
  expediting: boolean
}>()

const emit = defineEmits<{
  (e: 'expedite', ticket: TicketView): void
  (e: 'action', payload: { ticket: TicketView; action: string }): void
  (e: 'reassign', ticket: TicketView): void
  (e: 'update:note', value: string): void
  (e: 'update:deliveryNote', value: string): void
  (e: 'update:reassignDept', value: string): void
  (e: 'update:reassignNote', value: string): void
}>()
</script>

<template>
  <a-list-item class="ticket-item">
    <div class="ticket-row">
      <div class="ticket-main">
        <div class="ticket-title-line">
          <span class="ticket-desc">{{ ticket.description }}</span>
          <a-tooltip v-if="role === 'guest' && ticket.canExpedite" title="加急：提升优先级并缩短等待">
            <a-button
              type="text"
              size="small"
              class="expedite-btn"
              :loading="expediting"
              aria-label="加急需求"
              @click="emit('expedite', ticket)"
            >
              <ThunderboltOutlined />
            </a-button>
          </a-tooltip>
          <a-tag class="ticket-tag" :color="ticket.priority === 'urgent' ? 'red' : 'default'">
            {{ ticket.priority === 'urgent' ? '紧急' : '普通' }}
          </a-tag>
          <a-tag class="ticket-tag" :color="statusTagColor(ticket)">{{ ticket.statusLabel }}</a-tag>
        </div>
        <div class="ticket-meta">
          {{ ticket.room }} 房 · {{ ticket.dept }} · {{ ticket.id }}
          <span v-if="role === 'staff' && ticket.assigneeName"> · 接单人 {{ ticket.assigneeName }}</span>
          <span v-if="ticket.alert"> · {{ ticket.alert }}</span>
        </div>
        <div v-if="role === 'staff' && ticket.profileHints?.length" class="ticket-profile-hints" role="note">
          <span class="ticket-profile-hints-label">住客画像</span>
          {{ ticket.profileHints.join('；') }}
        </div>
      </div>

      <div v-if="ticket.actions.length" class="ticket-side">
        <a-input
          v-if="role === 'staff' && ticket.status === 'dispatched'"
          :value="note"
          size="small"
          allow-clear
          placeholder="拒绝理由（选填）"
          class="action-note"
          @update:value="emit('update:note', $event)"
        />
        <a-input
          v-else-if="role === 'guest' && ticket.needsNote"
          :value="note"
          size="small"
          placeholder="退回说明"
          class="action-note"
          @update:value="emit('update:note', $event)"
        />
        <a-input
          v-else-if="role === 'staff' && ticket.actions.includes('交付')"
          :value="deliveryNote"
          size="small"
          aria-label="交付说明"
          placeholder="交付说明"
          class="action-note"
          @update:value="emit('update:deliveryNote', $event)"
        />
        <a-space :size="6" wrap class="ticket-btns">
          <a-button
            v-for="act in ticket.actions"
            :key="act"
            size="small"
            :type="act === '接单' || act === '交付' ? 'primary' : 'default'"
            :danger="act === '拒绝'"
            :ghost="act !== '接单'"
            @click="emit('action', { ticket, action: act })"
          >
            {{ act }}
          </a-button>
        </a-space>
      </div>
    </div>

    <div v-if="ticket.canReassign" class="reassign">
      <a-select
        :value="reassignDept"
        size="small"
        placeholder="目标部门"
        class="reassign-dept"
        :options="DEPT_OPTIONS"
        @update:value="emit('update:reassignDept', $event)"
      />
      <a-input
        :value="reassignNote"
        size="small"
        placeholder="改派原因"
        class="reassign-note"
        @update:value="emit('update:reassignNote', $event)"
      />
      <a-button type="primary" size="small" @click="emit('reassign', ticket)">改派</a-button>
    </div>
  </a-list-item>
</template>

<style scoped>
.expedite-btn {
  color: #f59e0b !important;
  font-size: 18px;
  padding: 0 6px;
  height: 28px;
}
.expedite-btn:hover {
  color: #ea580c !important;
  background: rgba(245, 158, 11, 0.12) !important;
}
.ticket-item {
  border-bottom: 1px solid var(--border, #e2e8f0);
  display: block;
}
.ticket-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.ticket-main {
  flex: 1;
  min-width: 0;
}
.ticket-title-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  line-height: 1.35;
}
.ticket-desc {
  font-weight: 500;
  font-size: 14px;
  color: var(--text, #0f172a);
  overflow-wrap: anywhere;
}
.ticket-meta {
  font-size: 12px;
  color: var(--text-muted, #64748b);
  margin-top: 2px;
  line-height: 1.3;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ticket-tag {
  margin: 0 !important;
  line-height: 18px;
  font-size: 12px;
}
.ticket-side {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 6px;
  flex-shrink: 0;
  max-width: min(100%, 420px);
}
.ticket-btns {
  justify-content: flex-end;
}
.reassign {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--border, #e2e8f0);
}
.reassign-dept { width: 128px; }
.reassign-note { flex: 1; min-width: 120px; max-width: 220px; }
.action-note {
  width: 148px;
  flex-shrink: 0;
}
.ticket-profile-hints {
  margin-top: 8px;
  padding: 8px 10px;
  font-size: 12px;
  line-height: 1.45;
  color: #713f12;
  background: #fefce8;
  border: 1px solid #fde68a;
  border-radius: 8px;
}
.ticket-profile-hints-label {
  display: inline-block;
  margin-right: 6px;
  font-weight: 600;
  color: #a16207;
}
@media (max-width: 640px) {
  .ticket-side {
    width: 100%;
    max-width: none;
    justify-content: flex-start;
  }
  .action-note {
    flex: 1;
    min-width: 120px;
  }
  .reassign-dept { width: 100%; }
  .reassign-note { max-width: none; }
}
</style>
