<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { message } from 'ant-design-vue'
import type { Dayjs } from 'dayjs'
import dayjs from 'dayjs'
import 'dayjs/locale/zh-cn'
import {
  fetchGuestProfile,
  patchGuestProfile,
  searchGuestDirectory,
  type GuestProfile,
  type GuestProfilePreference,
} from '@/api/v1'

dayjs.locale('zh-cn')

const guestId = ref<string>('')
const guestSuggest = ref<{ value: string; label: string }[]>([])
const asOf = ref<Dayjs>(dayjs())
const loading = ref(false)
const profile = ref<GuestProfile | null>(null)

const editOpen = ref(false)
const editType = ref('pillow')
const editValue = ref<string>('')
const editClear = ref(false)
const editReason = ref('')
const patchLoading = ref(false)

const prefTypeLabel: Record<string, string> = {
  pillow: '枕头',
  water: '补水',
  amenity: '用品',
}

function toAsOfIso(d: Dayjs): string {
  return `${d.format('YYYY-MM-DDTHH:mm:ss')}+08:00`
}

function normalizeGuestId(raw: string) {
  return raw.trim().toUpperCase()
}

async function onGuestSearch(text: string) {
  try {
    const rows = await searchGuestDirectory(text)
    guestSuggest.value = rows.map((g) => ({ value: g.id, label: g.label }))
  } catch {
    guestSuggest.value = []
  }
}

function useNowAsOf() {
  asOf.value = dayjs()
}

async function queryProfile() {
  const id = normalizeGuestId(guestId.value)
  if (!id) {
    message.warning('请输入住客 ID，如 G005')
    return
  }
  guestId.value = id
  loading.value = true
  profile.value = null
  try {
    profile.value = await fetchGuestProfile(id, toAsOfIso(asOf.value))
  } catch (e) {
    message.error((e as Error).message || '查询失败')
  } finally {
    loading.value = false
  }
}

function openEdit(record: GuestProfilePreference) {
  editType.value = record.type
  editValue.value = record.value
  editClear.value = false
  editReason.value = ''
  editOpen.value = true
}

async function submitEdit() {
  if (!guestId.value) return
  if (!editReason.value.trim()) {
    message.warning('请填写修改原因')
    return
  }
  patchLoading.value = true
  try {
    profile.value = await patchGuestProfile(guestId.value, {
      pref_type: editType.value,
      value: editClear.value ? null : editValue.value,
      reason: editReason.value.trim(),
    })
    message.success('已保存修正')
    editOpen.value = false
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    patchLoading.value = false
  }
}

onMounted(() => {
  void onGuestSearch('')
})
</script>

<template>
  <div class="profile-page">
    <a-card title="住客画像" class="block">
      <p class="lead">
        帮您回答三件事：<strong>这位客人历来在意什么服务、依据哪些已完成的工单、要不要纠正误判。</strong>
        客房员工在相关工单上会看到同款提示，便于送水、换枕时更贴合习惯。
      </p>
      <ul class="mgr-uses">
        <li><strong>接待 / 回访前</strong>：看人是否习惯补水、指定枕型，提前沟通或备品有个参考。</li>
        <li><strong>投诉或重复要同一样东西</strong>：点开「依据」核对是否确有过完成记录，避免空口对质。</li>
        <li><strong>同住搞错人</strong>：用「修正」去掉不该挂在该客人名下的条目，并写明原因留痕。</li>
      </ul>
      <p class="lead sub">
        列表里出现的，多是<strong>多次都要过且已送达</strong>的日常需求，或<strong>明确换过并完成</strong>的枕具等；
        仅订过餐、打扫过一次、只送过一次水，通常不会出现在这里。
      </p>
      <a-form layout="inline" class="query-form" @submit.prevent="queryProfile">
        <a-form-item label="住客 ID">
          <a-auto-complete
            v-model:value="guestId"
            :options="guestSuggest"
            style="min-width: 280px"
            placeholder="选当前在住，或输入已退房客人编号"
            @search="onGuestSearch"
          />
        </a-form-item>
        <a-form-item label="查到何时为止">
          <a-space>
            <a-date-picker
              v-model:value="asOf"
              show-time
              format="YYYY-MM-DD HH:mm"
              style="width: 200px"
            />
            <a-button @click="useNowAsOf">看到最新</a-button>
          </a-space>
        </a-form-item>
        <a-form-item>
          <a-button type="primary" html-type="submit" :loading="loading">查询画像</a-button>
        </a-form-item>
      </a-form>
      <a-typography-text type="secondary" class="hint">
        下拉为<strong>目前在店</strong>客人；已退房但要查历史习惯的，直接输入客人编号即可。时点请选「看到最新」，才包含今天刚完成的送水、换枕。
      </a-typography-text>
    </a-card>

    <a-spin :spinning="loading">
      <template v-if="profile">
        <a-row :gutter="[16, 16]" class="stats">
          <a-col :xs="24" :sm="8">
            <a-statistic title="累计服务请求（次）" :value="profile.request_count ?? '—'" />
          </a-col>
          <a-col :xs="24" :sm="8">
            <a-statistic title="关联工单（张）" :value="profile.ticket_count ?? '—'" />
          </a-col>
          <a-col :xs="24" :sm="8">
            <a-statistic title="值得关注的习惯（条）" :value="profile.preferences.length" />
          </a-col>
        </a-row>

        <a-alert
          v-for="(note, i) in profile.notices"
          :key="i"
          type="info"
          show-icon
          class="block notice"
          :message="note"
        />

        <a-card title="建议重点留意的服务习惯" class="block">
          <a-empty
            v-if="!profile.preferences.length"
            description="截至所选时点，暂无足够依据归纳为稳定习惯（可关注上方蓝色说明）"
          />
          <a-table
            v-else
            size="small"
            :pagination="false"
            :data-source="profile.preferences"
            row-key="type"
            :columns="[
              { title: '类型', dataIndex: 'type', key: 'type' },
              { title: '值', dataIndex: 'value', key: 'value' },
              { title: '建议', dataIndex: 'status', key: 'status' },
              { title: '依据（可追溯工单/记录）', dataIndex: 'source_event_ids', key: 'ev', ellipsis: true },
              { title: '操作', key: 'act', width: 88 },
            ]"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'type'">
                {{ prefTypeLabel[record.type] || record.type }}
              </template>
              <template v-else-if="column.key === 'status'">
                {{ record.status === 'effective' ? '可采纳' : record.status }}
              </template>
              <template v-else-if="column.key === 'ev'">
                {{ (record.source_event_ids || []).join('、') }}
              </template>
              <template v-else-if="column.key === 'act'">
                <a-button type="link" size="small" @click="openEdit(record)">修正</a-button>
              </template>
            </template>
          </a-table>
        </a-card>

        <a-card
          v-if="profile.excluded_ticket_ids?.length || profile.own_ticket_ids?.length"
          title="数据核对：工单是否算在这位客人名下"
          class="block"
        >
          <p v-if="profile.own_ticket_ids?.length">
            <strong>算本人：</strong>{{ profile.own_ticket_ids.join('、') }}
          </p>
          <p v-if="profile.excluded_ticket_ids?.length" class="excluded">
            <strong>未算本人（同住/换房他人单，仅供核对）：</strong>{{ profile.excluded_ticket_ids.join('、') }}
          </p>
        </a-card>
      </template>
    </a-spin>

    <a-modal
      v-model:open="editOpen"
      title="修正画像"
      ok-text="保存"
      :confirm-loading="patchLoading"
      @ok="submitEdit"
    >
      <a-form layout="vertical">
        <a-form-item label="偏好类型">
          <a-input :value="prefTypeLabel[editType] || editType" disabled />
        </a-form-item>
        <a-form-item label="新值">
          <a-input v-model:value="editValue" :disabled="editClear" placeholder="如 荞麦枕" />
        </a-form-item>
        <a-form-item>
          <a-checkbox v-model:checked="editClear">撤回该项偏好（置空）</a-checkbox>
        </a-form-item>
        <a-form-item label="原因" required>
          <a-textarea v-model:value="editReason" :rows="3" placeholder="必填，写入审计" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<style scoped>
.profile-page {
  max-width: 960px;
}
.block {
  margin-bottom: 16px;
}
.lead {
  margin-bottom: 8px;
  color: var(--text-secondary, #64748b);
  font-size: 13px;
}
.lead.sub {
  margin-bottom: 16px;
}
.mgr-uses {
  margin: 0 0 12px;
  padding-left: 1.25rem;
  color: var(--text-secondary, #475569);
  font-size: 13px;
  line-height: 1.6;
}
.mgr-uses li {
  margin-bottom: 4px;
}
.lead code {
  font-size: 12px;
}
.query-form {
  flex-wrap: wrap;
  gap: 8px 0;
}
.hint {
  display: block;
  margin-top: 8px;
  font-size: 12px;
}
.stats {
  margin-bottom: 16px;
}
.notice {
  margin-bottom: 12px;
}
.excluded {
  color: #b45309;
  margin-bottom: 0;
}
</style>