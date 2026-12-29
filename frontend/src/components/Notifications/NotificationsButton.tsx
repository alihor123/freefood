import { AnimatePresence, motion } from "framer-motion"
import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react"
import { Link, useLocation, useNavigate } from "react-router-dom"
import ChevronIcon from "../../assets/icons/chevron-right.svg?react"
import StoreLogo from "../StoreLogo/StoreLogo"
import { useAuth } from "../../contexts/AuthContext"
import { useNotifications } from "../../contexts/NotificationsContext"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"
import { formatRelativeTime } from "../../services/relativeTime"
import FullScreenSheet from "../FullScreenSheet/FullScreenSheet"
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
          {notification.price_unit && <span className={styles.priceUnit}>за {notification.price_unit}</span>}
          {hasPreviousPrice && previousPrice !== null && <span className={styles.oldPrice}>{priceFormatter.format(previousPrice / 100)} ₽</span>}
          {notification.discount_percent > 0 && <span className={styles.discount}>−{priceFormatter.format(notification.discount_percent)}%</span>}
        </span>
        {notification.loyalty_card && notification.price_kopecks !== null && <span className={styles.loyaltyCard}>Цена по карте</span>}
        <span className={styles.meta}>
          <StoreLogo name={notification.store_name} className={styles.storeLogo} />
          <span>{notification.store_name}</span>
          <time dateTime={notification.created_at}>{formatRelativeTime(notification.created_at)}</time>
        </span>
      </span>
    </>
  )
}

// Открывает уведомления поверх текущей вкладки.
export default function NotificationsButton() {
  const { hasUnread } = useNotifications()
  const location = useLocation()
  const navigate = useNavigate()

  // Сохраняет вкладку для возврата после закрытия шторки.
  function openNotifications() {
    navigate("/notifications", { state: { backgroundLocation: location } })
  }

  return (
    <button type="button" className={`${styles.button} ${hasUnread ? styles.hasNotifications : ""}`} aria-label="Уведомления" onClick={openNotifications}>
      <span className={`${styles.icon} ${styles.bellIcon}`} aria-hidden="true" />
    </button>
  )
}

// Показывает историю уведомлений при открытии её маршрута.
export function NotificationsSheet({ open, covered, overlay }: { open: boolean, covered: boolean, overlay?: ReactNode }) {
  const { user } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const {
    items, loading, failed, loadingMore, hasMore, loadMoreFailed, hasUnread,
    readingAll, reload, loadNextPage, markRead, markAllRead
  } = useNotifications()
  const showLoading = useDelayedLoading(loading)
  const showLoadingMore = useDelayedLoading(loadingMore)
  const sentinelRef = useRef<HTMLDivElement | null>(null)
  const userId = user?.id

  // Обновляет историю при открытии, до показа пустого списка.
  useLayoutEffect(function loadNotificationsOnRouteOpen() {
    if (open && userId !== undefined) void reload()
  }, [open, reload, userId])

  // Возвращает вкладку, а при входе из бота открывает каталог.
  function closeNotifications() {
    if (location.state?.backgroundLocation) navigate(-1)
    else navigate("/", { replace: true })
  }

  // Закрывает шторку по запросу компонента.
  function changeOpen(isOpen: boolean) {
    if (!isOpen) closeNotifications()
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
    }, { root: sentinel.parentElement, rootMargin: "160px" })
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [hasMore, loadMoreFailed, loadNextPage, loading, loadingMore, open, items.length])

  return (
      <FullScreenSheet
        open={open}
        onOpenChange={changeOpen}
        title="Уведомления"
        covered={covered}
        overlay={overlay}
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
        {userId !== undefined && loading && showLoading && items.length === 0 && (
          <div className={styles.list} aria-label="Загружаем уведомления">
            {Array.from({ length: 9 }, (_, index) => (
              <div className={`${styles.item} ${styles.notificationSkeleton}`} key={index} aria-hidden="true">
                <span className={styles.skeletonThumbnail} />
                <span className={styles.skeletonDetails}>
                  <span className={styles.skeletonTitle} />
                  <span className={styles.skeletonPrice} />
                  <span className={styles.skeletonMeta} />
                </span>
              </div>
            ))}
          </div>
        )}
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
                      state={{ returnTo: "/notifications", backgroundLocation: location }} onClick={() => readNotification(item.id)}>
                      <NotificationContent notification={item} />
                      <ChevronIcon className={styles.icon} aria-hidden="true" />
                    </Link>
              })}
              {hasMore && <div ref={sentinelRef} className={styles.loadMoreState}>
                {showLoadingMore && <BottomLoader />}
                {loadMoreFailed && <span role="status">Не удалось загрузить следующие уведомления</span>}
              </div>}
            </div>)}
      </FullScreenSheet>
  )
}
