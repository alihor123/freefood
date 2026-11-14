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
  const listRequestId = useRef(0)
  const listPending = useRef(false)
  const readAtById = useRef(new Map<number, string>())
  const pendingReads = useRef(new Set<number>())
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
    const requestId = ++listRequestId.current
    listPending.current = true
    setLoading(true)
    setFailed(false)
    setLoadingMore(false)
    setLoadMoreFailed(false)

    try {
      const page = await getNotifications()
      if (listRequestId.current !== requestId) return
      setItems(mergeNotifications([], page.items))
      setHasMore(page.items.length === NOTIFICATIONS_PAGE_SIZE)
      setHasOlderUnread(page.hasOlderUnread)
    }
    catch {
      if (listRequestId.current === requestId) setFailed(true)
    }
    finally {
      if (listRequestId.current === requestId) {
        listPending.current = false
        setLoading(false)
      }
    }
  }, [status])

  // Загружает следующую страницу от самого старого уже показанного уведомления.
  async function loadNextPage() {
    if (status !== "authenticated" || listPending.current || !hasMore || !items.length) return
    const requestId = ++listRequestId.current
    listPending.current = true
    setLoadingMore(true)
    setLoadMoreFailed(false)

    try {
      const oldestId = items[items.length - 1].id
      const page = await getNotifications(oldestId)
      if (listRequestId.current !== requestId) return
      setItems((current) => mergeNotifications(current, page.items))
      setHasMore(page.items.length === NOTIFICATIONS_PAGE_SIZE)
      setHasOlderUnread(page.hasOlderUnread)
    } catch {
      if (listRequestId.current === requestId) setLoadMoreFailed(true)
    } finally {
      if (listRequestId.current === requestId) {
        listPending.current = false
        setLoadingMore(false)
      }
    }
  }

  // Сразу отмечает уведомление и откатывает изменение при ошибке сервера.
  async function markRead(id: number) {
    if (status !== "authenticated" || pendingReads.current.has(id)) return
    const currentGeneration = generation.current
    const item = items.find((notification) => notification.id === id)
    if (item?.read_at || readAtById.current.has(id)) return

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
      listRequestId.current += 1
      listPending.current = false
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
    listRequestId.current += 1
    listPending.current = false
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

    // Игнорирует ответы предыдущего профиля или закрытого приложения.
    return function ignoreNotificationResponses() {
      generation.current += 1
      listRequestId.current += 1
    }
  }, [reload, status, userId])

  // Прямая ссылка из бота открывает товар и отмечает его уведомление прочитанным.
  useEffect(function readLinkedNotification() {
    if (status !== "authenticated" || userId === undefined) return
    const url = new URL(window.location.href)
    const rawId = url.searchParams.get("notification_id") ?? url.searchParams.get("notification")
    if (!rawId) return
    const id = Number(rawId)
    if (!Number.isSafeInteger(id) || id <= 0) return

    url.searchParams.delete("notification")
    url.searchParams.delete("notification_id")
    window.history.replaceState(window.history.state, "", url)
    void markRead(id)
  }, [status, userId])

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
