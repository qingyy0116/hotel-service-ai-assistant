<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { fetchCurrentBill, type V1Bill } from '@/api/v1'

const router = useRouter()
const loading = ref(false)
const bill = ref<V1Bill | null>(null)

const columns = [
  { title: '时间', dataIndex: 'time', key: 'time', width: 200 },
  { title: '类别', dataIndex: 'kind', key: 'kind', width: 100 },
  { title: '项目', dataIndex: 'title', key: 'title' },
  { title: '金额', dataIndex: 'amount', key: 'amount', width: 120, align: 'right' as const },
]

const rows = computed(() =>
  (bill.value?.items ?? []).map((item) => ({
    key: item.id,
    time: new Date(item.occurred_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }),
    kind: item.kind_name,
    title: item.title,
    amount: `¥${item.amount}`,
  })),
)

async function load() {
  loading.value = true
  try {
    bill.value = await fetchCurrentBill()
  } catch (e) {
    message.error((e as Error).message || '暂时无法查询账单，请稍后重试')
  } finally {
    loading.value = false
  }
}

function backToWorkbench() {
  void router.push('/app')
}

onMounted(load)
</script>

<template>
  <div class="bill-page">
    <header class="bill-topbar app-fixed-topbar">
      <div class="bar-inner">
        <div>
          <div class="bar-title">我的账单</div>
          <div v-if="bill" class="bar-user">
            {{ bill.room ? `${bill.room} 房` : '' }} {{ bill.stay ? `· 入住 ${bill.stay}` : '' }}
          </div>
        </div>
        <a-space>
          <a-button ghost @click="backToWorkbench">返回工作台</a-button>
          <a-button ghost :loading="loading" @click="load">刷新</a-button>
        </a-space>
      </div>
    </header>

    <main class="bill-main app-body-below-topbar">
      <a-spin :spinning="loading">
        <a-card v-if="bill && bill.has_data" class="hotel-card" :title="`本次入住消费明细（共 ${rows.length} 项）`">
          <a-table :columns="columns" :data-source="rows" :pagination="false" size="middle" />
          <div class="bill-total">
            <span>合计</span>
            <strong>¥{{ bill.total }}</strong>
          </div>
          <p class="bill-tip">金额按整数分累加，明细合计与票面合计一致。</p>
        </a-card>

        <a-card v-else-if="bill" class="hotel-card" title="本次入住账单">
          <a-result status="info" title="暂无可用账单数据" :sub-title="bill.message" />
          <div class="bill-actions">
            <a-button @click="backToWorkbench">返回工作台</a-button>
          </div>
          <p class="bill-tip">可在工作台向助手提出「转人工客服」，由前台协助核对。</p>
        </a-card>

        <a-empty v-else description="尚未加载账单" />
      </a-spin>
    </main>
  </div>
</template>

<style scoped>
.bill-page {
  min-height: 100vh;
}
.bill-topbar {
  background: rgba(255, 255, 255, 0.94) !important;
  backdrop-filter: saturate(180%) blur(18px);
  -webkit-backdrop-filter: saturate(180%) blur(18px);
  color: var(--navy);
  padding: 0 24px;
  min-height: var(--app-topbar-height, 72px);
  display: flex;
  align-items: center;
  border-bottom: 1px solid var(--border);
}
.bar-inner {
  width: 100%;
  max-width: 1080px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.bar-title {
  font-size: 18px;
  font-weight: 600;
}
.bar-user {
  font-size: 12px;
  opacity: 0.85;
}
.bill-main {
  max-width: 1080px;
  margin: 0 auto;
  padding: 24px 20px 48px;
}
.bill-total {
  display: flex;
  justify-content: flex-end;
  align-items: baseline;
  gap: 12px;
  margin-top: 16px;
  font-size: 15px;
}
.bill-total strong {
  font-size: 24px;
  color: var(--primary);
}
.bill-tip {
  margin: 12px 0 0;
  color: #64748b;
  font-size: 12px;
}
.bill-actions {
  display: flex;
  justify-content: center;
}
</style>
