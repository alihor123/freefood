import { useEffect, useState } from "react"
import { Link, useLocation } from "react-router-dom"
import ChevronIcon from "../../assets/icons/chevron-right.svg?react"
import { useAuth } from "../../contexts/AuthContext"
import BottomSheet from "../BottomSheet/BottomSheet"
import { getNotifications, type Notification } from "./notifications.api"
import styles from "./NotificationsButton.module.css"

const priceFormatter = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 })
const timeFormatter = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short" })

// Показывает подробности уведомления о скидке.
function NotificationContent({ notification }: { notification: Notification }) {
  return (
    <div className={styles.details}>
      <div className={styles.discount}>Скидка {priceFormatter.format(notification.discount_percent)}%</div>
      <div className={styles.name}>{notification.product_name}</div>
      <div className={styles.meta}>
        {notification.store_name}
        {notification.price_kopecks !== null && ` · ${priceFormatter.format(notification.price_kopecks / 100)} ₽`}
      </div>
      <time className={styles.meta} dateTime={notification.created_at}>
        {timeFormatter.format(new Date(notification.created_at))}
      </time>
    </div>
  )
}

// Открывает список уведомлений и загружает его содержимое.
export default function NotificationsButton() {
  const { user } = useAuth()
  const location = useLocation()
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<Notification[]>([])
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [loadVersion, setLoadVersion] = useState(0)
  const userId = user?.id

  // Обновляет историю после входа и при открытии списка.
  useEffect(function loadNotificationsOnOpen() {
    if (userId === undefined) return
    const controller = new AbortController()

    // Запрашивает уведомления и игнорирует ответ после отмены запроса.
    async function loadNotifications() {
      try {
        const notifications = await getNotifications(controller.signal)
        if (!controller.signal.aborted) setItems(notifications)
      } catch {
        if (!controller.signal.aborted) setFailed(true)
      } finally {
        if (!controller.signal.aborted) setLoading(false)
      }
    }

    void loadNotifications()
    return () => controller.abort()
  }, [loadVersion, userId])

  // Открывает окно и запускает новую загрузку.
  function openNotifications() {
    setLoading(true)
    setFailed(false)
    setOpen(true)
    setLoadVersion((version) => version + 1)
  }

  // Закрывает окно после перехода к товару.
  function closeNotifications() {
    setOpen(false)
  }

  return (
    <>
      <button type="button" className={`${styles.button} ${userId !== undefined && items.length > 0 ? styles.hasNotifications : ""}`} aria-label="Уведомления" onClick={openNotifications}>
        <span className={`${styles.icon} ${styles.bellIcon}`} aria-hidden="true" />
      </button>
      <BottomSheet open={open} onOpenChange={setOpen} title="Уведомления" size="tall">
        {userId === undefined && <div className={styles.state}>Откройте приложение через Telegram, чтобы увидеть уведомления</div>}
        {userId !== undefined && loading && <div className={styles.state} role="status">Загружаем уведомления…</div>}
        {userId !== undefined && !loading && failed && <div className={styles.state}>Не удалось загрузить уведомления</div>}
        {userId !== undefined && !loading && !failed && (items.length === 0
          ? <div className={`${styles.state} ${styles.emptyState}`}>
              <span className={`${styles.emptyIcon} ${styles.bellIcon}`} aria-hidden="true" />
              <span>Уведомлений пока нет</span>
            </div>
          : <div className={styles.list}>
              {items.map((item) => item.product_id === null
                ? <div key={item.id} className={styles.item}><NotificationContent notification={item} /></div>
                : <Link key={item.id} className={styles.item} to={`/products/${item.product_id}`}
                    state={{ returnTo: location.pathname, backgroundLocation: location }} onClick={closeNotifications}>
                    <NotificationContent notification={item} />
                    <ChevronIcon className={styles.icon} aria-hidden="true" />
                  </Link>)}
            </div>)}
      </BottomSheet>
    </>
  )
}
