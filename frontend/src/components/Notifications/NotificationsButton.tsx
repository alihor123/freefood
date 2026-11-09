import { AnimatePresence, motion } from "framer-motion"
import { useEffect, useRef, useState } from "react"
import { Link, useLocation } from "react-router-dom"
import ChevronIcon from "../../assets/icons/chevron-right.svg?react"
import MagnitLogo from "../../assets/magnit.svg?react"
import { useAuth } from "../../contexts/AuthContext"
import { useNotifications } from "../../contexts/NotificationsContext"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"
import { formatRelativeTime } from "../../services/relativeTime"
import BottomSheet from "../BottomSheet/BottomSheet"
import BottomLoader from "../Loading/BottomLoader"
import type { Notification } from "./notifications.api"
import styles from "./NotificationsButton.module.css"

const priceFormatter = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 })

// Показывает фото и цену товара из уведомления.
function NotificationContent({ notification }: { notification: Notification }) {
  const previousPrice = notification.previous_price_kopecks
  const hasPreviousPrice = previousPrice !== null
    && notification.price_kopecks !== null
    && previousPrice > notification.price_kopecks

  return (
    <>
      <span className={styles.thumbnail}>
        {notification.image_url && <img src={notification.image_url} alt="" />}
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
  const {
    items, loading, failed, loadingMore, hasMore, loadMoreFailed, hasUnread,
    readingAll, reload, loadNextPage, markRead, markAllRead
  } = useNotifications()
  const showLoading = useDelayedLoading(loading)
  const showLoadingMore = useDelayedLoading(loadingMore)
  const sentinelRef = useRef<HTMLDivElement | null>(null)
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

  // Отмечает всю историю прочитанной, включая ещё не загруженные страницы.
  function readAllNotifications() {
    void markAllRead()
  }

  // Подгружает следующую страницу при приближении к концу области прокрутки.
  useEffect(function observeNotificationHistory() {
    const sentinel = sentinelRef.current
    if (!open || !sentinel || !hasMore || loading || loadingMore || loadMoreFailed) return
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) void loadNextPage()
    }, { root: sentinel.parentElement?.parentElement ?? null, rootMargin: "160px" })
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [hasMore, loadMoreFailed, loadNextPage, loading, loadingMore, open, items.length])

  return (
    <>
      <button type="button" className={`${styles.button} ${userId !== undefined && hasUnread ? styles.hasNotifications : ""}`} aria-label="Уведомления" onClick={openNotifications}>
        <span className={`${styles.icon} ${styles.bellIcon}`} aria-hidden="true" />
      </button>
      <BottomSheet
        open={open}
        onOpenChange={setOpen}
        title="Уведомления"
        size="tall"
        footer={
          <AnimatePresence initial={false}>
            {userId !== undefined && !loading && !failed && hasUnread && (
              <motion.div
                className={styles.footer}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 4 }}
                transition={{ duration: 0.05 }}
              >
                <button type="button" className={styles.readAllButton} disabled={readingAll} onClick={readAllNotifications}>
                  Прочитать все
                </button>
              </motion.div>
            )}
          </AnimatePresence>
        }
      >
        {userId === undefined && <div className={styles.state}>Откройте приложение через Telegram, чтобы увидеть уведомления</div>}
        {userId !== undefined && loading && showLoading && items.length === 0 && <div className={styles.state} role="status">Загружаем уведомления…</div>}
        {userId !== undefined && !loading && failed && items.length === 0 && <div className={styles.state}>Не удалось загрузить уведомления</div>}
        {userId !== undefined && (items.length === 0 && !loading && !failed
          ? <div className={`${styles.state} ${styles.emptyState}`}>
              <span className={`${styles.emptyIcon} ${styles.bellIcon}`} aria-hidden="true" />
              <span>Уведомлений пока нет</span>
            </div>
          : items.length > 0 && <div className={styles.list}>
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
              {hasMore && <div ref={sentinelRef} className={styles.loadMoreState}>
                {showLoadingMore && <BottomLoader />}
                {loadMoreFailed && <span role="status">Не удалось загрузить следующие уведомления</span>}
              </div>}
            </div>)}
      </BottomSheet>
    </>
  )
}
