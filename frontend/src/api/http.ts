import axios, {
  AxiosInstance,
  InternalAxiosRequestConfig,
  AxiosResponse,
  AxiosError,
} from 'axios'
import { ElMessage } from 'element-plus'
import router from '@/router'
import { useSiteStore } from '@/stores/site'

const http: AxiosInstance = axios.create({
  baseURL: '/api/v1',
  timeout: 120000,
  headers: {
    'Content-Type': 'application/json',
  },
})

http.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    const token = localStorage.getItem('access_token')
    if (token && config.headers) {
      // 魔搭网关会拦截带 Authorization 头的请求（平台级 403），改用自定义头携带 JWT
      config.headers['X-Auth-Token'] = token
    }
    // 站点 CRUD 本身不注入 X-Site-Id（按路径 site_id 鉴权）
    const url = config.url || ''
    const isSitesApi = url === '/sites' || url.startsWith('/sites/') || url.startsWith('/sites?')
    if (!isSitesApi && config.headers) {
      try {
        const siteId = useSiteStore().currentSiteId
        if (siteId != null) {
          config.headers['X-Site-Id'] = String(siteId)
        }
      } catch {
        // Pinia 尚未就绪时跳过
      }
    }
    return config
  },
  (error: AxiosError) => Promise.reject(error),
)

// 401 去重：token 过期后，页面加载的并发请求与轮询定时器会各自收到 401，
// 逐条弹 toast 就是登录页弹出一排"登录已过期"的原因。只提示并跳转一次，
// 其余 401 静默处理；登录成功后复位（resetAuthExpiredFlag）。
let authExpiredHandled = false

export function resetAuthExpiredFlag(): void {
  authExpiredHandled = false
}

// 502/503/504 自动重试：Vercel→魔搭代理层在部署后偶发连接挂起（约 30s 上游
// 超时才返回 502），同一端点重试通常立即成功。仅对幂等 GET 重试（最多 2 次，
// 间隔递增），网络错误（无 response）同样处理。注意：本拦截器必须注册在
// 统一错误提示之前，重试成功即吞掉错误，不弹"服务器错误"toast。
const RETRYABLE_STATUS = new Set([502, 503, 504])
type RetryConfig = InternalAxiosRequestConfig & { __retryCount?: number }

http.interceptors.response.use(undefined, (error: AxiosError) => {
  const config = error?.config as RetryConfig | undefined
  const status = error?.response?.status
  const method = (config?.method || '').toLowerCase()
  const retryable =
    method === 'get' && config && (status === undefined || RETRYABLE_STATUS.has(status))
  if (retryable) {
    const count = config.__retryCount ?? 0
    if (count < 2) {
      config.__retryCount = count + 1
      return new Promise((resolve) => setTimeout(resolve, 500 * (count + 1))).then(() =>
        http(config),
      )
    }
  }
  return Promise.reject(error)
})

// 响应拦截：统一错误处理
http.interceptors.response.use(
  (response: AxiosResponse) => response.data,
  (error: AxiosError<{ detail?: string | Record<string, unknown> }>) => {
    const status = error?.response?.status
    if (status === 401) {
      localStorage.removeItem('access_token')
      if (!authExpiredHandled) {
        authExpiredHandled = true
        ElMessage.error('登录已过期，请重新登录')
        if (router.currentRoute.value.path !== '/login') {
          router.replace('/login')
        }
      }
    } else if (status === 403) {
      ElMessage.error('没有权限访问该资源')
    } else if (typeof status === 'number' && status >= 500) {
      const detail = error?.response?.data?.detail
      ElMessage.error(typeof detail === 'string' && detail ? detail : '服务器错误，请稍后重试')
    } else {
      const detail = error?.response?.data?.detail
      let msg: string
      if (detail && typeof detail === 'object' && 'errors' in (detail as Record<string, unknown>)) {
        const d = detail as { message?: string; errors?: string[]; warnings?: string[] }
        const lines = [...(d.errors || []), ...(d.warnings || []).map((w) => `提示：${w}`)]
        msg = lines.length ? `${d.message || '操作被拦截'}：${lines.join('；')}` : JSON.stringify(detail)
      } else {
        msg = (detail as string) ?? error?.message ?? '请求失败'
      }
      ElMessage.error(typeof msg === 'string' ? msg : JSON.stringify(msg))
    }
    return Promise.reject(error)
  },
)

export default http
