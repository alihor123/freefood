import { AnimatePresence, motion } from "framer-motion"
import { BrowserRouter, matchPath, Navigate, Route, Routes, useLocation, useMatch } from "react-router-dom"
import { Dialog, Modal, ModalOverlay } from "react-aria-components"
import { useLayoutEffect, useRef, useState, type FocusEvent } from "react"
import Loading from "./components/Loading/Loading"
import { NotificationsSheet } from "./components/Notifications/NotificationsButton"
import { useAuth } from "./contexts/AuthContext"
import { CatalogProvider } from "./contexts/CatalogContext"
import { CityProvider, useCity } from "./contexts/CityContext"
import { TrackingStateProvider } from "./contexts/TrackingContext"
import AppLayout from "./layouts/AppLayout/AppLayout"
import CatalogPage from "./pages/CatalogPage/CatalogPage"
import ProductPage from "./pages/ProductPage/ProductPage"
import ProfilePage from "./pages/ProfilePage/ProfilePage"
import TrackingPage from "./pages/TrackingPage/TrackingPage"
import RegisterPage from "./pages/RegisterPage/RegisterPage"
import { useVkDeepLinks } from "./hooks/useVkDeepLinks"
import styles from "./RootRouter.module.css"

type ProductBackgroundState = { backgroundLocation?: ReturnType<typeof useLocation> }

const MotionModalOverlay = motion.create(ModalOverlay)

// При открытии уведомлений по прямой ссылке оставляет каталог под шторкой.
function pageUnderNotifications(location: ReturnType<typeof useLocation>) {
  return (location.state as ProductBackgroundState | null)?.backgroundLocation
    ?? { ...location, pathname: "/" }
}

// Показывает состояние входа или открывает доступ к маршрутам.
function AuthGate() {
  const { status, error } = useAuth()
  const location = useLocation()

  if (status === "registration") {
    const returnTo = `${location.pathname}${location.search}${location.hash}`
    return <Navigate to="/register" replace state={{ returnTo }} />
  }
  if (status !== "authenticated") {
    const message = status === "reconnecting"
      ? "Ждём восстановления соединения…"
      : status === "telegram-required"
        ? "Вход доступен только через Telegram или VK"
        : status === "error"
        ? error ?? "Не удалось проверить авторизацию"
        : undefined

    return (
      <main className={styles.authLoader}>
        <Loading message={message} />
      </main>
    )
  }

  return null
}

// Подключает браузерные маршруты и общие данные каталога и отслеживаний.
export default function RootRouter() {
  return (
    <BrowserRouter>
      <VkDeepLinkSync />
      <Routes>
        <Route path="/register" element={<RegistrationGate />} />
        <Route path="*" element={<AuthenticatedApp />} />
      </Routes>
    </BrowserRouter>
  )
}

// Подключает передачу VK deeplink-событий в React Router.
function VkDeepLinkSync() {
  useVkDeepLinks()
  return null
}

// Открывает форму только с подтверждённым состоянием регистрации.
function RegistrationGate() {
  const { status } = useAuth()
  const location = useLocation()
  const returnTo = (location.state as { returnTo?: string } | null)?.returnTo
  const safeReturnTo = returnTo?.startsWith("/") && !returnTo.startsWith("//")
    ? returnTo
    : "/"
  if (status === "registration") return <RegisterPage returnTo={safeReturnTo} />
  if (status === "authenticated") return <Navigate to={safeReturnTo} replace />
  return <AuthGate />
}

// Монтирует данные приложения только после завершённой регистрации.
function AuthenticatedApp() {
  const { status, user } = useAuth()
  if (status !== "authenticated" || !user) return <AuthGate />
  return <CityProvider key={user.id}><CityRoutes /></CityProvider>
}

// Сбрасывает каталог при смене города.
function CityRoutes() {
  const { city } = useCity()
  return (
    <TrackingStateProvider>
      <CatalogProvider key={city?.id}>
        <RoutedViews />
      </CatalogProvider>
    </TrackingStateProvider>
  )
}

// Открывает товар поверх текущего маршрута и сохраняет экран под ним.
function RoutedViews() {
  const location = useLocation()
  const openerRef = useRef<HTMLElement | null>(null)
  const [overlayPresent, setOverlayPresent] = useState(false)
  const backgroundLocation = (location.state as ProductBackgroundState | null)?.backgroundLocation
  const isProductOverlay = useMatch("/products/:productId") !== null
  const pageLocation = isProductOverlay ? backgroundLocation : location
  const notificationsLocation = pageLocation && matchPath("/notifications", pageLocation.pathname) ? pageLocation : undefined
  const routeLocation = notificationsLocation ? pageUnderNotifications(notificationsLocation) : pageLocation
  const backgroundInert = isProductOverlay || overlayPresent

  // Сохраняет блокировку фона до завершения анимации закрытия.
  useLayoutEffect(function keepBackgroundInert() {
    if (!isProductOverlay) return
    setOverlayPresent(true)
  }, [isProductOverlay, location.pathname])

  // Запоминает последний элемент с фокусом на фоновом экране.
  function rememberOpener(event: FocusEvent<HTMLDivElement>) {
    if (event.currentTarget.contains(event.target)) openerRef.current = event.target
  }

  // Разблокирует фон и возвращает фокус после выхода карточки.
  function restoreFocusAfterProduct() {
    setOverlayPresent(false)
    // Вложенный диалог сам возвращает фокус в уведомления.
    if (notificationsLocation) return
    // Ждёт снятия inert перед восстановлением фокуса.
    requestAnimationFrame(function focusPreviousControl() {
      openerRef.current?.focus({ preventScroll: true })
    })
  }

  const productLayer = (
    <AnimatePresence onExitComplete={restoreFocusAfterProduct}>
      {isProductOverlay && (
        <MotionModalOverlay
          key={location.pathname}
          isOpen
          isKeyboardDismissDisabled
          className={styles.productOverlay}
          data-product-overlay="true"
          initial={{ y: "100%" }}
          animate={{ y: 0 }}
          exit={{ y: "100%" }}
          transition={{ duration: 0.32, ease: [0.22, 1, 0.36, 1] }}
        >
          <Modal>
            <Dialog aria-label="Карточка товара" className={styles.productDialog}>
              <Routes location={location}>
                <Route path="/products/:productId" element={<ProductPage />} />
              </Routes>
            </Dialog>
          </Modal>
        </MotionModalOverlay>
      )}
    </AnimatePresence>
  )

  return (
    <>
      <div inert={backgroundInert} onFocusCapture={rememberOpener}>
        {routeLocation && (
          <Routes location={routeLocation}>
            <Route element={<AppLayout />}>
              <Route path="/" element={<CatalogPage />} />
              <Route path="/tracking" element={<TrackingPage />} />
              <Route path="/profile" element={<ProfilePage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
          </Routes>
        )}
      </div>
      <NotificationsSheet
        open={Boolean(notificationsLocation)}
        covered={Boolean(notificationsLocation) && backgroundInert}
        overlay={notificationsLocation ? productLayer : undefined}
      />
      {!notificationsLocation && productLayer}
    </>
  )
}
