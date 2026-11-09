import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { useAuth } from "./AuthContext"
import { useToast } from "./ToastContext"
import { getNotifications, markAllNotificationsRead, markNotificationRead, NOTIFICATIONS_PAGE_SIZE, type Notification } from "../components/Notifications/notifications.api"

type NotificationsContextValue = {
  items: Notification[]
  loading: boolean
  failed: boolean
  loadingMore: boolean
  hasMore: boolean
  loadMoreFailed: boolean
  hasUnread: boolean
  readingAll: boolean
  reload: () => Promise<void>
  loadNextPage: () => Promise<void>
  markRead: (id: number) => Promise<void>
  markAllRead: () => Promise<void>
}

const NotificationsContext = createContext<NotificationsContextValue | null>(null)

// Предоставляет общий список уведомлений для всех вкладок приложения.
export function NotificationsProvider({ children }: { children: ReactNode }) {
  const { status, user } = useAuth()
  const userId = user?.id
  const { showToast } = useToast()
  const [items, setItems] = useState<Notification[]>([])
  const [loading, setLoading] = useState(false)
  const [failed, setFailed] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [hasMore, setHasMore] = useState(false)
  const [loadMoreFailed, setLoadMoreFailed] = useState(false)
  const [hasOlderUnread, setHasOlderUnread] = useState(false)
  const [readingAll, setReadingAll] = useState(false)
  const generation = useRef(0)
  const request = useRef<AbortController | null>(null)
  const readAtById = useRef(new Map<number, string>())
  const pendingReads = useRef(new Set<number>())
  const appendRequest = useRef<AbortController | null>(null)
  const appendInFlight = useRef(false)
  const hasUnread = hasOlderUnread || items.some((item) => item.read_at === null)

  // Объединяет страницы в том же порядке, что использует сервер для курсора.
  function mergeNotifications(current: Notification[], incoming: Notification[]) {
    const byId = new Map(current.map((item) => [item.id, item]))
    incoming.forEach((item) => byId.set(item.id, {
      ...item,
      read_at: readAtById.current.get(item.id) ?? item.read_at
    }))
    return Array.from(byId.values())
  }

  // Загружает уведомления и сохраняет более новые отметки о прочтении.
  const reload = useCallback(async function reloadNotifications() {
    if (status !== "authenticated") return
    request.current?.abort()
    appendRequest.current?.abort()
    appendRequest.current = null
    appendInFlight.current = false
    const controller = new AbortController()
    request.current = controller
    const currentGeneration = generation.current
    setLoading(true)
    setFailed(false)
    setLoadingMore(false)
    setLoadMoreFailed(false)

    try {
      const page = await getNotifications(controller.signal)
      if (generation.current !== currentGeneration || request.current !== controller) return
      setItems(mergeNotifications([], page.items))
      setHasMore(page.items.length === NOTIFICATIONS_PAGE_SIZE)
      setHasOlderUnread(page.hasOlderUnread)
    }
    catch {
      if (generation.current === currentGeneration && request.current === controller && !controller.signal.aborted) setFailed(true)
    }
    finally {
      if (generation.current === currentGeneration && request.current === controller) {
        request.current = null
        setLoading(false)
      }
    }
  }, [status])

  // Загружает следующую страницу от самого старого уже показанного уведомления.
  async function loadNextPage() {
    if (status !== "authenticated" || appendInFlight.current || !hasMore || !items.length) return
    appendInFlight.current = true
    const currentGeneration = generation.current
    const controller = new AbortController()
    appendRequest.current?.abort()
    appendRequest.current = controller
    setLoadingMore(true)
    setLoadMoreFailed(false)

    try {
      const oldestId = items[items.length - 1].id
      const page = await getNotifications(controller.signal, oldestId)
      if (generation.current !== currentGeneration || appendRequest.current !== controller) return
      setItems((current) => mergeNotifications(current, page.items))
      setHasMore(page.items.length === NOTIFICATIONS_PAGE_SIZE)
      setHasOlderUnread(page.hasOlderUnread)
    } catch {
      if (generation.current === currentGeneration && appendRequest.current === controller && !controller.signal.aborted) setLoadMoreFailed(true)
    } finally {
      if (generation.current === currentGeneration && appendRequest.current === controller) {
        appendRequest.current = null
        appendInFlight.current = false
        setLoadingMore(false)
      }
    }
  }

  // Сразу отмечает уведомление и откатывает изменение при ошибке сервера.
  async function markRead(id: number) {
    if (status !== "authenticated" || pendingReads.current.has(id)) return
    const currentGeneration = generation.current
    const item = items.find((notification) => notification.id === id)
    if (!item || item.read_at || readAtById.current.has(id)) return

    const optimisticReadAt = new Date().toISOString()
    pendingReads.current.add(id)
    readAtById.current.set(id, optimisticReadAt)
    setItems((current) => current.map((item) => item.id === id ? { ...item, read_at: optimisticReadAt } : item))

    try {
      const result = await markNotificationRead(id)
      if (generation.current !== currentGeneration || !pendingReads.current.has(id)) return
      readAtById.current.set(id, result.read_at)
      setItems((current) => current.map((item) => item.id === id ? { ...item, read_at: result.read_at } : item))
    }
    catch {
      if (generation.current !== currentGeneration || !pendingReads.current.has(id)) return
      readAtById.current.delete(id)
      setItems((current) => current.map((item) => item.id === id ? { ...item, read_at: null } : item))
      showToast({ type: "error", message: "Не удалось отметить уведомление прочитанным" })
    }
    finally {
      if (generation.current === currentGeneration) pendingReads.current.delete(id)
    }
  }

  // Отмечает всю историю и сохраняет уже загруженные страницы.
  async function markAllRead() {
    if (status !== "authenticated" || readingAll || !hasUnread) return
    const currentGeneration = generation.current
    setReadingAll(true)

    try {
      const { read_at } = await markAllNotificationsRead()
      if (generation.current !== currentGeneration) return

      // Ответы страниц, запрошенных до отметки, могут содержать старые статусы.
      request.current?.abort()
      request.current = null
      appendRequest.current?.abort()
      appendRequest.current = null
      appendInFlight.current = false
      setLoading(false)
      setLoadingMore(false)
      setHasOlderUnread(false)
      pendingReads.current.clear()
      readAtById.current.clear()
      setItems((current) => current.map((item) => item.read_at ? item : { ...item, read_at }))
    }
    catch {
      if (generation.current === currentGeneration) {
        showToast({ type: "error", message: "Не удалось отметить уведомления прочитанными" })
      }
    }
    finally {
      if (generation.current === currentGeneration) setReadingAll(false)
    }
  }

  // Загружает список после готовности авторизации и очищает данные при смене аккаунта.
  useEffect(function syncNotificationsWithAccount() {
    generation.current += 1
    request.current?.abort()
    request.current = null
    appendRequest.current?.abort()
    appendRequest.current = null
    appendInFlight.current = false
    pendingReads.current.clear()
    readAtById.current.clear()
    setItems([])
    setLoading(false)
    setFailed(false)
    setLoadingMore(false)
    setHasMore(false)
    setLoadMoreFailed(false)
    setHasOlderUnread(false)
    setReadingAll(false)
    if (status === "authenticated" && userId !== undefined) void reload()

    // Отменяет запросы предыдущего профиля или закрытого приложения.
    return function cancelNotificationLoad() {
      generation.current += 1
      request.current?.abort()
      appendRequest.current?.abort()
    }
  }, [reload, status, userId])

  return (
    <NotificationsContext.Provider value={{ items, loading, failed, loadingMore, hasMore, loadMoreFailed, hasUnread, readingAll, reload, loadNextPage, markRead, markAllRead }}>
      {children}
    </NotificationsContext.Provider>
  )
}

// Возвращает список уведомлений и действия внутри провайдера.
export function useNotifications() {
  const context = useContext(NotificationsContext)
  if (!context) throw new Error("useNotifications нужно вызывать внутри NotificationsProvider")
  return context
}
