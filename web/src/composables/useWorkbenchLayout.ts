/**
 * 工作台工单列表的滚动高度计算。
 *
 * 工单区需要在固定顶栏下方占满剩余视口，并扣同屏的住客对话块、员工切换条、
 * 状态标签等动态高度。这里用 ResizeObserver 跟踪这些块的实际高度，避免
 * 把一大段布局测量逻辑堆在视图组件里。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch, type Ref, type WatchSource } from 'vue'

const TOPBAR = 72
const MAIN_V_PAD = 32
const TICKETS_HEAD = 57
const STACK_GAP = 16

const MIN_SCROLL_HEIGHT = 200

export function useWorkbenchLayout(options: {
  role: WatchSource<string>
  guestBlockRef: Ref<HTMLElement | null>
  staffSwitchRef: Ref<HTMLElement | null>
  ticketsTabsRef: Ref<HTMLElement | null>
}) {
  const { role, guestBlockRef, staffSwitchRef, ticketsTabsRef } = options
  const roleValue = () => (typeof role === 'function' ? (role as () => string)() : role.value)

  const viewportH = ref(typeof window !== 'undefined' ? window.innerHeight : 800)
  const guestBlockH = ref(220)
  const staffSwitchH = ref(0)
  const ticketsTabsH = ref(44)

  let guestRo: ResizeObserver | undefined
  let staffRo: ResizeObserver | undefined
  let ticketsRo: ResizeObserver | undefined

  function measureGuestBlock() {
    guestBlockH.value = guestBlockRef.value?.offsetHeight ?? 220
  }

  function measureStaffSwitch() {
    staffSwitchH.value = staffSwitchRef.value
      ? staffSwitchRef.value.offsetHeight + STACK_GAP
      : 0
  }

  function measureTicketTabs() {
    ticketsTabsH.value = ticketsTabsRef.value?.offsetHeight ?? 0
  }

  function measureAll() {
    measureGuestBlock()
    measureStaffSwitch()
    measureTicketTabs()
  }

  function bindResizeObservers() {
    if (typeof ResizeObserver === 'undefined') return
    if (guestBlockRef.value && !guestRo) {
      guestRo = new ResizeObserver(() => measureGuestBlock())
      guestRo.observe(guestBlockRef.value)
    }
    if (staffSwitchRef.value && !staffRo) {
      staffRo = new ResizeObserver(() => measureStaffSwitch())
      staffRo.observe(staffSwitchRef.value)
    }
    if (ticketsTabsRef.value && !ticketsRo) {
      ticketsRo = new ResizeObserver(() => measureTicketTabs())
      ticketsRo.observe(ticketsTabsRef.value)
    }
  }

  function onViewportResize() {
    viewportH.value = window.innerHeight
    measureGuestBlock()
    measureTicketTabs()
    if (roleValue() !== 'guest') measureStaffSwitch()
  }

  const ticketScrollStyle = computed(() => {
    const guest = roleValue() === 'guest' ? guestBlockH.value + STACK_GAP : 0
    const staffFoot = roleValue() === 'staff' ? staffSwitchH.value : 0
    const h =
      viewportH.value -
      TOPBAR -
      MAIN_V_PAD -
      guest -
      TICKETS_HEAD -
      ticketsTabsH.value -
      staffFoot -
      STACK_GAP
    const height = Math.max(MIN_SCROLL_HEIGHT, Math.floor(h))
    return { height: `${height}px`, maxHeight: `${height}px` }
  })

  onMounted(() => {
    window.addEventListener('resize', onViewportResize)
    nextTick(() => {
      measureAll()
      bindResizeObservers()
    })
  })

  onUnmounted(() => {
    window.removeEventListener('resize', onViewportResize)
    guestRo?.disconnect()
    staffRo?.disconnect()
    ticketsRo?.disconnect()
    guestRo = undefined
    staffRo = undefined
    ticketsRo = undefined
  })

  // 角色切换时重新测量；状态标签数量变化由调用方传 tabsRev 触发。
  watch(role, () => {
    nextTick(() => {
      measureAll()
      bindResizeObservers()
    })
  })

  return { ticketScrollStyle, measureGuestBlock, measureTicketTabs }
}
