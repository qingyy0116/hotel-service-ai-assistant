<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { Dayjs } from 'dayjs'
import dayjs from 'dayjs'
import 'dayjs/locale/zh-cn'
import type { V1Desk } from '@/api/v1'
import TicketDetailDrawer from '@/components/manager/TicketDetailDrawer.vue'
import ReassignModal from '@/components/manager/ReassignModal.vue'
import TicketTable from '@/components/manager/TicketTable.vue'
import {
  formatDateLabel,
  isTodayTicket,
  ticketDateKey,
  ticketsOnDate,
  todayDateKey,
} from '@/composables/useManagerDesk'
import {
  buildStatusTabs,
  filterTicketsByStatus,
  groupTicketsByDept,
  groupTicketsByRoom,
  type StatusFilterKey,
} from '@/utils/ticketGroups'

dayjs.locale('zh-cn')

const props = defineProps<{ desk: V1Desk | null }>()
const emit = defineEmits<{ (e: 'refresh'): void }>()

const search = ref('')
const scope = ref<'today' | 'all' | 'history'>('today')
const pickDay = ref<Dayjs>(dayjs())
const drawerOpen = ref(false)
const drawerId = ref<string | null>(null)
const reassignOpen = ref(false)
const reassignId = ref<string | null>(null)

const statusFilter = ref<StatusFilterKey>('all')
const groupBy = ref<'status' | 'room' | 'dept'>('status')
const activeGroupKeys = ref<string[]>([])

const allTickets = computed(() => props.desk?.tickets ?? [])
const selectedDateKey = computed(() => pickDay.value.format('YYYY-MM-DD'))

const scopeList = computed(() => {
  let list = allTickets.value
  if (scope.value === 'today') {
    list = list.filter(isTodayTicket)
  } else if (scope.value === 'all') {
    list = list.filter((t) => ticketDateKey(t) === selectedDateKey.value)
  }
  const q = search.value.trim().toLowerCase()
  if (!q) return list
  return list.filter(
    (t) =>
      t.id.toLowerCase().includes(q) ||
      t.description.toLowerCase().includes(q) ||
      String(t.room).includes(q) ||
      t.dept_name.includes(q),
  )
})

// 状态计数基于日期范围 + 搜索，不含状态筛选，避免切换标签后其余计数归零。
const statusTabs = computed(() => buildStatusTabs(scopeList.value))
const statusTabKey = computed({
  get: () => statusFilter.value as string,
  set: (value: string) => {
    statusFilter.value = value as StatusFilterKey
  },
})
const statusFilteredList = computed(() => filterTicketsByStatus(scopeList.value, statusFilter.value))
const groups = computed(() => {
  if (groupBy.value === 'room') return groupTicketsByRoom(statusFilteredList.value)
  if (groupBy.value === 'dept') return groupTicketsByDept(statusFilteredList.value)
  return []
})
const tableScrollX = computed(() => (scope.value === 'all' ? 1040 : 960))
const emptyDescription = computed(() => {
  if (!props.desk) return '正在加载工单…'
  if (search.value.trim()) return '没有匹配的工单'
  if (statusFilter.value !== 'all') return '该状态下暂无工单'
  if (scope.value === 'today') return '今日尚未产生工单'
  if (scope.value === 'history') return '暂无工单'
  return '该日暂无工单'
})

watch(
  () => [groupBy.value, statusFilter.value, scope.value, search.value],
  () =>
    nextTick(() => {
      activeGroupKeys.value = groups.value.map((group) => group.key)
    }),
  { immediate: true },
)

const dayTotal = computed(() => {
  if (scope.value === 'today') {
    return allTickets.value.filter(isTodayTicket).length
  }
  if (scope.value === 'history') return allTickets.value.length
  return ticketsOnDate(allTickets.value, selectedDateKey.value)
})

function countByDay(current: Dayjs): number {
  return ticketsOnDate(allTickets.value, current.format('YYYY-MM-DD'))
}

function applySearch(v: string) {
  search.value = v
}

function onCalendarSelect(value: Dayjs) {
  pickDay.value = value
  scope.value = 'all'
}

watch(scope, (mode) => {
  if (mode === 'today') {
    pickDay.value = dayjs()
  }
})

function openDetail(record: { id: string }) {
  drawerId.value = record.id
  drawerOpen.value = true
}

function openReassign(id: string) {
  reassignId.value = id
  reassignOpen.value = true
}

function onReassignDone() {
  emit('refresh')
}
</script>

<template>
  <div class="tickets-page">
    <a-typography-title :level="4" class="page-title">全店工单</a-typography-title>

    <a-typography-paragraph type="secondary" class="page-desc">
      历史工单展示全部日期的工单，包含今日新增和历史归档。
    </a-typography-paragraph>

    <a-card class="hotel-card toolbar-card" :bordered="false">
      <a-flex wrap="wrap" gap="middle" align="center" justify="space-between">
        <a-segmented
          v-model:value="scope"
          :options="[
            { label: '今日工单', value: 'today' },
            { label: '按日期查看', value: 'all' },
            { label: '历史工单', value: 'history' },
          ]"
        />
        <a-input-search
          :value="search"
          placeholder="搜索工单号、描述、房号、部门"
          style="width: min(360px, 100%)"
          allow-clear
          @update:value="applySearch"
        />
      </a-flex>

      <a-divider style="margin: 16px 0" />

      <a-flex
        wrap="wrap"
        gap="middle"
        align="center"
        justify="space-between"
        class="status-toolbar"
      >
        <a-tabs
          v-model:activeKey="statusTabKey"
          size="small"
          :animated="false"
          class="status-tabs"
        >
          <a-tab-pane
            v-for="tab in statusTabs"
            :key="tab.key"
            :tab="`${tab.label} ${tab.count}`"
          />
        </a-tabs>
        <a-segmented
          v-model:value="groupBy"
          :options="[
            { label: '按状态', value: 'status' },
            { label: '按房间', value: 'room' },
            { label: '按部门', value: 'dept' },
          ]"
        />
      </a-flex>

      <a-space wrap style="margin-top: 12px">
        <a-tag v-if="scope === 'today'" color="processing">今天 · {{ todayDateKey() }}</a-tag>
        <a-tag v-else-if="scope === 'history'" color="blue">全部日期</a-tag>
        <a-tag v-else color="blue">{{ formatDateLabel(selectedDateKey) }}</a-tag>
        <a-typography-text type="secondary">共 {{ dayTotal }} 条</a-typography-text>
        <a-typography-text v-if="search || statusFilter !== 'all'" type="secondary">
          （筛选后 {{ statusFilteredList.length }} 条）
        </a-typography-text>
      </a-space>
    </a-card>

    <a-row v-if="scope === 'all'" :gutter="[16, 16]" class="content-row">
      <a-col :xs="24" :xl="8">
        <a-card class="hotel-card calendar-card" title="日历" :bordered="false" size="small">
          <a-calendar
            v-model:value="pickDay"
            :fullscreen="false"
            @select="onCalendarSelect"
          >
            <template #dateCellRender="{ current }">
              <div v-if="countByDay(current)" class="cal-badge-wrap">
                <a-badge
                  :count="countByDay(current)"
                  :number-style="{ fontSize: '10px', boxShadow: 'none' }"
                  :overflow-count="99"
                />
              </div>
            </template>
          </a-calendar>
          <a-alert
            type="info"
            show-icon
            message="点击日期可查看该日全部工单"
            style="margin-top: 8px"
          />
        </a-card>
      </a-col>

      <a-col :xs="24" :xl="16">
        <a-card class="hotel-card table-card" :bordered="false">
          <template #title>
            <a-space>
              <span>{{ formatDateLabel(selectedDateKey) }}工单</span>
              <a-tag>{{ statusFilteredList.length }} 条</a-tag>
            </a-space>
          </template>

          <TicketTable
            v-if="groupBy === 'status'"
            :tickets="statusFilteredList"
            :page-size="10"
            :show-size-changer="true"
            :scroll-x="tableScrollX"
            :empty-description="emptyDescription"
            @detail="openDetail"
            @reassign="openReassign"
          />
          <template v-else>
            <a-collapse v-model:activeKey="activeGroupKeys" :bordered="false" class="ticket-groups">
              <a-collapse-panel v-for="group in groups" :key="group.key">
                <template #header>
                  <a-space>
                    <span class="group-title">{{ group.label }}</span>
                    <a-tag>{{ group.tickets.length }} 条</a-tag>
                  </a-space>
                </template>
                <TicketTable
                  :tickets="group.tickets"
                  :paginated="false"
                  :scroll-x="tableScrollX"
                  empty-description="该分组暂无工单"
                  @detail="openDetail"
                  @reassign="openReassign"
                />
              </a-collapse-panel>
            </a-collapse>
            <a-empty v-if="!groups.length" :description="emptyDescription">
              <a-button type="link" @click="statusFilter = 'all'">查看全部状态</a-button>
            </a-empty>
          </template>
        </a-card>
      </a-col>
    </a-row>

    <a-card
      v-else
      class="hotel-card table-card"
      :bordered="false"
      :title="scope === 'history' ? '历史工单列表' : '今日工单列表'"
    >
      <TicketTable
        v-if="groupBy === 'status'"
        :tickets="statusFilteredList"
        :page-size="12"
        :show-size-changer="false"
        :scroll-x="tableScrollX"
        :empty-description="emptyDescription"
        @detail="openDetail"
        @reassign="openReassign"
      >
        <template #emptyExtra>
          <a-button v-if="search || statusFilter !== 'all'" type="link" @click="statusFilter = 'all'">
            查看全部状态
          </a-button>
          <a-button v-else-if="scope === 'today'" type="link" @click="scope = 'all'">
            在日历中查看往日
          </a-button>
        </template>
      </TicketTable>
      <template v-else>
        <a-collapse v-model:activeKey="activeGroupKeys" :bordered="false" class="ticket-groups">
          <a-collapse-panel v-for="group in groups" :key="group.key">
            <template #header>
              <a-space>
                <span class="group-title">{{ group.label }}</span>
                <a-tag>{{ group.tickets.length }} 条</a-tag>
              </a-space>
            </template>
            <TicketTable
              :tickets="group.tickets"
              :paginated="false"
              :scroll-x="tableScrollX"
              empty-description="该分组暂无工单"
              @detail="openDetail"
              @reassign="openReassign"
            />
          </a-collapse-panel>
        </a-collapse>
        <a-empty v-if="!groups.length" :description="emptyDescription">
          <a-button type="link" @click="statusFilter = 'all'">查看全部状态</a-button>
        </a-empty>
      </template>
    </a-card>

    <TicketDetailDrawer v-model:open="drawerOpen" :ticket-id="drawerId" />
    <ReassignModal v-model:open="reassignOpen" :ticket-id="reassignId" @done="onReassignDone" />
  </div>
</template>

<style scoped>
.tickets-page {
  max-width: 1280px;
}
.page-title {
  margin: 0 0 4px !important;
}
.page-desc {
  margin-bottom: 16px !important;
}
.toolbar-card {
  margin-bottom: 16px;
}
.content-row {
  align-items: stretch;
}
.calendar-card :deep(.ant-picker-calendar) {
  background: transparent;
}
.calendar-card :deep(.ant-picker-calendar-header) {
  padding: 0 0 8px;
}
.cal-badge-wrap {
  display: flex;
  justify-content: center;
  margin-top: 2px;
}
.table-card :deep(.ant-card-head) {
  border-bottom: 1px solid var(--card-border);
}
.status-tabs :deep(.ant-tabs-content-holder) {
  display: none;
}
.status-tabs :deep(.ant-tabs-nav) {
  margin-bottom: 0;
}
.ticket-groups :deep(.ant-collapse-item) {
  border-bottom: 1px solid var(--border, #e2e8f0);
}
.group-title {
  font-weight: 600;
}
</style>
