<script setup lang="ts">

import { computed } from 'vue'

import { useRouter } from 'vue-router'

import {

  AlertOutlined,

  ClockCircleOutlined,

  FireOutlined,

  ProfileOutlined,

} from '@ant-design/icons-vue'

import type { V1Desk } from '@/api/v1'

import {

  formatTicketTime,

  isTodayTicket,

  needsCoordination,

  priorityColor,

} from '@/composables/useManagerDesk'

import { statusTagColor } from '@/utils/ticketGroups'



const props = defineProps<{ desk: V1Desk | null }>()

const router = useRouter()



const tickets = computed(() => props.desk?.tickets ?? [])

const todayTickets = computed(() => tickets.value.filter(isTodayTicket))



const stats = computed(() => {

  const list = todayTickets.value

  return {

    total: tickets.value.length,

    today: list.length,

    urgent: list.filter((t) => t.priority === 'urgent').length,

    dispatched: list.filter((t) => t.status === 'dispatched').length,

    coordination: tickets.value.filter(needsCoordination).length,

  }

})



const recent = computed(() => todayTickets.value.slice(0, 8))



function goTickets() {

  router.push('/manager/tickets')

}



function goCoordination() {

  router.push('/manager/coordination')

}

</script>



<template>

  <div class="dash">

    <a-typography-title :level="4" class="dash-title">运营概览</a-typography-title>



    <a-row :gutter="[16, 16]">

      <a-col :xs="12" :sm="6">

        <a-card class="hotel-card stat-card" :bordered="false" hoverable @click="goTickets">

          <a-statistic title="今日工单" :value="stats.today">

            <template #prefix>

              <ProfileOutlined class="stat-icon stat-icon--primary" />

            </template>

          </a-statistic>

          <p class="stat-sub">全库共 {{ stats.total }} 条 · 含历史归档</p>

        </a-card>

      </a-col>

      <a-col :xs="12" :sm="6">

        <a-card class="hotel-card stat-card" :bordered="false" hoverable @click="goTickets">

          <a-statistic title="今日待接单" :value="stats.dispatched" value-style="color: #1d4ed8">

            <template #prefix>

              <ClockCircleOutlined class="stat-icon stat-icon--ice" />

            </template>

          </a-statistic>

        </a-card>

      </a-col>

      <a-col :xs="12" :sm="6">

        <a-card class="hotel-card stat-card" :bordered="false" hoverable @click="goTickets">

          <a-statistic title="今日紧急" :value="stats.urgent" value-style="color: #dc2626">

            <template #prefix>

              <FireOutlined class="stat-icon stat-icon--accent" />

            </template>

          </a-statistic>

        </a-card>

      </a-col>

      <a-col :xs="12" :sm="6">

        <a-card class="hotel-card stat-card" :bordered="false" hoverable @click="goCoordination">

          <a-statistic title="待协调" :value="stats.coordination">

            <template #prefix>

              <AlertOutlined class="stat-icon stat-icon--sky" />

            </template>

          </a-statistic>

        </a-card>

      </a-col>

    </a-row>



    <a-card class="hotel-card recent-card" :bordered="false" style="margin-top: 20px">

      <template #title>

        <a-space>

          <span>今日工单动态</span>

          <a-tag color="processing">实时</a-tag>

        </a-space>

      </template>

      <template #extra>

        <a-button type="link" @click="goTickets">前往全店工单</a-button>

      </template>

      <a-table

        :data-source="recent"

        :pagination="false"

        row-key="id"

        size="middle"

        bordered

        :columns="[

          { title: '工单', dataIndex: 'id', key: 'id', width: 132 },

          { title: '时间', key: 'at', width: 108 },

          { title: '描述', dataIndex: 'description', key: 'desc', ellipsis: true },

          { title: '房号', dataIndex: 'room', key: 'room', width: 72, align: 'center' },

          { title: '部门', dataIndex: 'dept_name', key: 'dept', width: 80 },

          { title: '状态', key: 'status', width: 128 },

        ]"

      >

        <template #bodyCell="{ column, record }">

          <template v-if="column.key === 'at'">

            {{ formatTicketTime(record.created_at) }}

          </template>

          <template v-else-if="column.key === 'status'">

            <a-space size="small">

              <a-tag :color="statusTagColor(record)">{{ record.status_label }}</a-tag>

              <a-tag v-if="record.priority === 'urgent'" :color="priorityColor(record.priority)">紧急</a-tag>

            </a-space>

          </template>

        </template>

        <template #emptyText>

          <a-empty description="今日暂无工单" />

        </template>

      </a-table>

    </a-card>

  </div>

</template>



<style scoped>

.dash {

  max-width: 1280px;

}

.dash-title {

  margin: 0 0 16px !important;

}

.stat-card {

  min-height: 108px;

  cursor: pointer;

  transition: transform 0.2s ease, box-shadow 0.2s ease;

}

.stat-card:hover {

  transform: translateY(-2px);

  box-shadow: var(--card-shadow);

}

.stat-sub {

  margin: 10px 0 0;

  font-size: 12px;

  color: var(--text-muted, #64748b);

}

.stat-icon {

  margin-right: 8px;

  font-size: 18px;

}

.stat-icon--primary {

  color: var(--blue-700);

}

.stat-icon--ice {

  color: #1d4ed8;

}

.stat-icon--accent {

  color: #dc2626;

}

.stat-icon--sky {

  color: #0284c7;

}

.recent-card :deep(.ant-card-head) {

  border-bottom: 1px solid var(--card-border);

}

</style>


