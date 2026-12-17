/**
 * 住客端主题：墨绿 + 暖米白 + 金色点缀（参考高端酒店 App 的克制风格）。
 * 只作用于住客端路由（见 App.vue 的 route.meta 判断），后台仍使用 theme.ts 的 Cobalt 主题。
 */
import { hotelTheme } from '@/theme'

const GREEN = '#2f4a3c'
const GREEN_DEEP = '#1f3329'

export const guestTheme = {
  ...hotelTheme,
  token: {
    ...hotelTheme.token,
    colorPrimary: GREEN,
    colorInfo: GREEN,
    colorSuccess: '#4f7a5b',
    colorWarning: '#b8924f',
    colorError: '#b4553f',
    colorTextBase: '#243029',
    colorTextSecondary: '#6f7a70',
    colorBgLayout: '#f7f5ef',
    colorBgContainer: '#ffffff',
    colorBorder: '#e7e3d8',
    colorLink: GREEN,
    borderRadius: 12,
    boxShadow: '0 1px 2px rgba(31, 51, 41, 0.04), 0 8px 24px rgba(31, 51, 41, 0.06)',
    fontFamily:
      '-apple-system, BlinkMacSystemFont, "SF Pro SC", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
    fontSize: 14,
  },
  components: {
    ...hotelTheme.components,
    Button: {
      ...(hotelTheme.components?.Button ?? {}),
      controlHeight: 42,
      primaryShadow: 'none',
      defaultShadow: 'none',
    },
    Input: {
      activeShadow: `0 0 0 2px ${GREEN}1f`,
    },
    Card: {
      paddingLG: 20,
    },
  },
}

export const guestColors = {
  green: GREEN,
  greenDeep: GREEN_DEEP,
  gold: '#b8924f',
  cream: '#f7f5ef',
  ink: '#243029',
}
