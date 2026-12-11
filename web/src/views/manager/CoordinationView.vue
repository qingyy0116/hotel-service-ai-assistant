<script setup lang="ts">

import { computed, ref } from 'vue'

import type { V1Desk } from '@/api/v1'

import TicketDetailDrawer from '@/components/manager/TicketDetailDrawer.vue'

import ReassignModal from '@/components/manager/ReassignModal.vue'

import { formatTicketTime, needsCoordination, priorityColor } from '@/composables/useManagerDesk'
import { statusTagColor } from '@/utils/ticketGroups'



const props = defineProps<{ desk: V1Desk | null }>()

const emit = defineEmits<{ (e: 'refresh'): void }>()



const drawerOpen = ref(false)

const drawerId = ref<string | null>(null)

const reassignOpen = ref(false)

const reassignId = ref<string | null>(null)



const list = computed(() => (props.desk?.tickets ?? []).filter(needsCoordination))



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

  <div class="coord-page">

    <a-typography-title :level="4" class="page-title">待协调</a-typography-title>

    <a-card class="hotel-card" :bordered="false">

      <a-alert

        type="info"

        show-icon

        message="仅展示异常单：无人可派、超时未接、员工拒绝等；正常待接单请到「全店工单」处理或改派。"

        style="margin-bottom: 16px"

      />

      <a-result

        v-if="!list.length"

        status="success"

        title="当前没有需要协调的工单"

        sub-title="各业务部门运转正常"

      />

      <a-table

        v-else

        :data-source="list"

        row-key="id"

        size="middle"

        bordered

        :pagination="{ pageSize: 10, showSizeChanger: true }"

      >

        <a-table-column title="工单号" data-index="id" key="id" :width="132" />

        <a-table-column title="建单" key="at" :width="108">

          <template #default="{ record }">

            {{ formatTicketTime(record.created_at) }}

          </template>

        </a-table-column>

        <a-table-column title="描述" data-index="description" key="desc" ellipsis />

        <a-table-column title="房号" data-index="room" key="room" :width="72" align="center" />

        <a-table-column title="部门" data-index="dept_name" key="dept" :width="88" />

        <a-table-column title="状态" key="status" :width="130">

          <template #default="{ record }">

            <a-tag :color="statusTagColor(record)">{{ record.status_label }}</a-tag>

          </template>

        </a-table-column>

        <a-table-column title="标记" data-index="alert" key="alert" :width="120" ellipsis />

        <a-table-column title="优先级" key="pri" :width="80" align="center">

          <template #default="{ record }">

            <a-tag :color="priorityColor(record.priority)">

              {{ record.priority === 'urgent' ? '紧急' : '普通' }}

            </a-tag>

          </template>

        </a-table-column>

        <a-table-column title="操作" key="act" :width="180" fixed="right">

          <template #default="{ record }">

            <a-space>

              <a-button type="link" size="small" @click="openDetail(record)">详情</a-button>

              <a-button

                v-if="record.can_reassign"

                type="primary"

                size="small"

                @click="openReassign(record.id)"

              >

                改派

              </a-button>

            </a-space>

          </template>

        </a-table-column>

      </a-table>

    </a-card>

  </div>



  <TicketDetailDrawer v-model:open="drawerOpen" :ticket-id="drawerId" />

  <ReassignModal v-model:open="reassignOpen" :ticket-id="reassignId" @done="onReassignDone" />

</template>



<style scoped>

.coord-page {

  max-width: 1280px;

}

.page-title {

  margin: 0 0 16px !important;

}

</style>


