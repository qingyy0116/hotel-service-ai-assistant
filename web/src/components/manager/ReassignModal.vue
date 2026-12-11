<script setup lang="ts">
import { ref, watch } from 'vue'
import { DEPT_OPTIONS, fetchStaff, postReassign, type V1StaffOption } from '@/api/v1'
import { message } from 'ant-design-vue'

const props = defineProps<{ open: boolean; ticketId: string | null }>()
const emit = defineEmits<{ 'update:open': [v: boolean]; done: [] }>()

const dept = ref<string>()
const assignee = ref<string>()
const note = ref('')
const submitting = ref(false)
const staffLoading = ref(false)
const staffList = ref<V1StaffOption[]>([])

async function loadStaff() {
  if (!dept.value) {
    staffList.value = []
    return
  }
  staffLoading.value = true
  try {
    staffList.value = await fetchStaff(dept.value)
  } catch (e) {
    message.error((e as Error).message)
    staffList.value = []
  } finally {
    staffLoading.value = false
  }
}

watch(
  () => props.open,
  (v) => {
    if (v) {
      dept.value = undefined
      assignee.value = undefined
      note.value = ''
      staffList.value = []
    }
  },
)

watch(dept, () => {
  assignee.value = undefined
  void loadStaff()
})

async function submit() {
  if (!props.ticketId || !dept.value) {
    message.warning('请选择目标部门')
    return
  }
  if (!note.value.trim()) {
    message.warning('改派原因不能为空')
    return
  }
  submitting.value = true
  try {
    await postReassign(props.ticketId, dept.value, note.value.trim(), assignee.value)
    message.success(assignee.value ? '已改派并指派员工' : '已改派')
    emit('update:open', false)
    emit('done')
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <a-modal
    :open="open"
    title="改派工单"
    :confirm-loading="submitting"
    :ok-button-props="{ disabled: !dept || !note.trim() }"
    ok-text="确认改派"
    @cancel="emit('update:open', false)"
    @ok="submit"
  >
    <a-form layout="vertical">
      <a-form-item label="目标部门" required>
        <a-select v-model:value="dept" placeholder="选择部门" :options="DEPT_OPTIONS" style="width: 100%" />
      </a-form-item>
      <a-form-item label="指定员工">
        <a-select
          v-model:value="assignee"
          allow-clear
          show-search
          :loading="staffLoading"
          :disabled="!dept"
          placeholder="不选则进入部门待接池"
          style="width: 100%"
          option-filter-prop="label"
        >
          <a-select-option
            v-for="s in staffList"
            :key="s.id"
            :value="s.id"
            :label="`${s.name}（${s.id}）`"
          >
            <span class="staff-opt" :class="{ 'staff-opt--idle': !s.busy }">
              {{ s.name }}（{{ s.id }}）{{ s.busy ? '· 忙碌' : '· 空闲' }}
            </span>
          </a-select-option>
        </a-select>
        <p class="staff-hint">浅蓝底表示当前无在办工单（未占用）；仍可指派忙碌员工。</p>
      </a-form-item>
      <a-form-item label="改派原因" required>
        <a-textarea v-model:value="note" :rows="3" maxlength="500" placeholder="填写改派原因，将记入处理记录" />
      </a-form-item>
    </a-form>
  </a-modal>
</template>

<style scoped>
.staff-hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--text-muted, #64748b);
}
:deep(.staff-opt) {
  display: block;
  padding: 4px 8px;
  margin: -4px -8px;
  border-radius: 6px;
}
:deep(.staff-opt--idle) {
  background: #e0f2fe;
  color: #0c4a6e;
}
</style>