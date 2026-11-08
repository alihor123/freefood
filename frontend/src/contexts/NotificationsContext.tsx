import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { useAuth } from "./AuthContext"
import { useToast } from "./ToastContext"
import { getNotifications, markNotificationRead, type Notification } from "../components/Notifications/notifications.api"

type NotificationsContextValue = {
  items: Notification[]
  loading: boolean
  failed: boolean
  reload: () => Promise<void>
  markRead: (id: number) => Promise<void>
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
  const generation = useRef(0)
  const request = useRef<AbortController | null>(null)
  const readAtById = useRef(new Map<number, string>())
  const pendingReads = useRef(new Set<number>())

  // Загружает уведомления и сохраняет более новые отметки о прочтении.
  const reload = useCallback(async function reloadNotifications() {
    if (status !== "authenticated") return
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const currentGeneration = generation.current
    setLoading(true)
    setFailed(false)

    try {
      const notifications = await getNotifications(controller.signal)
      if (generation.current !== currentGeneration || request.current !== controller) return
      setItems(notifications.map((item) => ({
        ...item,
        read_at: readAtById.current.get(item.id) ?? item.read_at
      })))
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
      if (generation.current !== currentGeneration) return
      readAtById.current.set(id, result.read_at)
      setItems((current) => current.map((item) => item.id === id ? { ...item, read_at: result.read_at } : item))
    }
    catch {
      if (generation.current !== currentGeneration) return
      readAtById.current.delete(id)
      setItems((current) => current.map((item) => item.id === id ? { ...item, read_at: null } : item))
      showToast({ type: "error", message: "Не удалось отметить уведомление прочитанным" })
    }
    finally {
      if (generation.current === currentGeneration) pendingReads.current.delete(id)
    }
  }

  // Загружает список после готовности авторизации и очищает данные при смене аккаунта.
  useEffect(function syncNotificationsWithAccount() {
    generation.current += 1
    request.current?.abort()
    request.current = null
    pendingReads.current.clear()
    readAtById.current.clear()
    setItems([])
    setLoading(false)
    setFailed(false)
    if (status === "authenticated" && userId !== undefined) void reload()

    // Отменяет запросы предыдущего профиля или закрытого приложения.
    return function cancelNotificationLoad() {
      generation.current += 1
      request.current?.abort()
    }
  }, [reload, status, userId])

  return (
    <NotificationsContext.Provider value={{ items, loading, failed, reload, markRead }}>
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
