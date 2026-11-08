import { useState } from "react"
import { Link, useLocation } from "react-router-dom"
import ChevronIcon from "../../assets/icons/chevron-right.svg?react"
import MagnitLogo from "../../assets/magnit.svg?react"
import { useAuth } from "../../contexts/AuthContext"
import { useNotifications } from "../../contexts/NotificationsContext"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"
import { formatRelativeTime } from "../../services/relativeTime"
import { categoryIcons } from "../../services/categoryIcons"
import BottomSheet from "../BottomSheet/BottomSheet"
import type { Notification } from "./notifications.api"
import styles from "./NotificationsButton.module.css"

const priceFormatter = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 })

// Показывает цену и описание уведомления о скидке.
function NotificationContent({ notification }: { notification: Notification }) {
  const categoryImage = notification.category_name ? categoryIcons[notification.category_name] : undefined
  const thumbnail = notification.is_category
    ? categoryImage ?? notification.image_url
    : notification.image_url ?? categoryImage
  const previousPrice = notification.previous_price_kopecks
  const hasPreviousPrice = previousPrice !== null
    && notification.price_kopecks !== null
    && previousPrice > notification.price_kopecks

  return (
    <>
      <span className={styles.thumbnail}>
        {thumbnail && <img src={thumbnail} alt="" />}
      </span>
      <span className={styles.details}>
        <span className={styles.title}>{notification.product_name}</span>
        <span className={styles.priceRow}>
          {notification.price_kopecks !== null && <span className={styles.price}>{priceFormatter.format(notification.price_kopecks / 100)} ₽</span>}
          {hasPreviousPrice && previousPrice !== null && <span className={styles.oldPrice}>{priceFormatter.format(previousPrice / 100)} ₽</span>}
          {notification.discount_percent > 0 && <span className={styles.discount}>−{priceFormatter.format(notification.discount_percent)}%</span>}
        </span>
        <span className={styles.meta}>
          {/магнит/i.test(notification.store_name) && <MagnitLogo className={styles.storeLogo} aria-hidden="true" />}
          <span>{notification.store_name}</span>
          <time dateTime={notification.created_at}>{formatRelativeTime(notification.created_at)}</time>
        </span>
      </span>
    </>
  )
}

// Открывает список уведомлений и показывает его текущее состояние.
export default function NotificationsButton() {
  const { user } = useAuth()
  const location = useLocation()
  const [open, setOpen] = useState(false)
  const { items, loading, failed, reload, markRead } = useNotifications()
  const showLoading = useDelayedLoading(loading)
  const userId = user?.id

  // Открывает окно и обновляет историю уведомлений.
  function openNotifications() {
    setOpen(true)
    if (userId !== undefined) void reload()
  }

  // Закрывает окно после перехода к товару.
  function closeNotifications() {
    setOpen(false)
  }

  // Отмечает уведомление прочитанным без задержки перехода.
  function readNotification(id: number) {
    void markRead(id)
  }

  return (
    <>
      <button type="button" className={`${styles.button} ${userId !== undefined && items.some((item) => item.read_at === null) ? styles.hasNotifications : ""}`} aria-label="Уведомления" onClick={openNotifications}>
        <span className={`${styles.icon} ${styles.bellIcon}`} aria-hidden="true" />
      </button>
      <BottomSheet open={open} onOpenChange={setOpen} title="Уведомления" size="tall">
        {userId === undefined && <div className={styles.state}>Откройте приложение через Telegram, чтобы увидеть уведомления</div>}
        {userId !== undefined && loading && showLoading && <div className={styles.state} role="status">Загружаем уведомления…</div>}
        {userId !== undefined && !loading && failed && <div className={styles.state}>Не удалось загрузить уведомления</div>}
        {userId !== undefined && !loading && !failed && (items.length === 0
          ? <div className={`${styles.state} ${styles.emptyState}`}>
              <span className={`${styles.emptyIcon} ${styles.bellIcon}`} aria-hidden="true" />
              <span>Уведомлений пока нет</span>
            </div>
          : <div className={styles.list}>
              {items.map((item) => {
                const className = `${styles.item} ${item.read_at === null ? styles.unread : ""}`
                return item.product_id === null
                  ? <button key={item.id} type="button" className={className} onClick={() => readNotification(item.id)}>
                      <NotificationContent notification={item} />
                    </button>
                  : <Link key={item.id} className={className} to={`/products/${item.product_id}`}
                      state={{ returnTo: location.pathname, backgroundLocation: location }} onClick={() => {
                        readNotification(item.id)
                        closeNotifications()
                      }}>
                      <NotificationContent notification={item} />
                      <ChevronIcon className={styles.icon} aria-hidden="true" />
                    </Link>
              })}
            </div>)}
      </BottomSheet>
    </>
  )
}
