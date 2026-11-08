import { AnimatePresence, motion, useReducedMotion } from "framer-motion"
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation, useMatch } from "react-router-dom"
import { useLayoutEffect, useRef, useState, type FocusEvent } from "react"
import Loading from "./components/Loading/Loading"
import { useAuth } from "./contexts/AuthContext"
import { CatalogProvider } from "./contexts/CatalogContext"
import { TrackingStateProvider } from "./contexts/TrackingContext"
import AppLayout from "./layouts/AppLayout/AppLayout"
import CatalogPage from "./pages/CatalogPage/CatalogPage"
import ProductPage from "./pages/ProductPage/ProductPage"
import ProfilePage from "./pages/ProfilePage/ProfilePage"
import TrackingPage from "./pages/TrackingPage/TrackingPage"
import styles from "./RootRouter.module.css"
import { useDelayedLoading } from "./hooks/useDelayedLoading"

type ProductBackgroundState = { backgroundLocation?: ReturnType<typeof useLocation> }

// Показывает состояние входа или открывает доступ к маршрутам.
function AuthGate() {
  const { status, error, retry } = useAuth()
  const showLoading = useDelayedLoading(status === "loading")

  if (status === "loading" && !showLoading) return null

  if (status === "loading" || status === "reconnecting" || status === "error" || status === "telegram-required") {
    const message = status === "reconnecting"
      ? "Ждём восстановления соединения…"
      : status === "telegram-required"
        ? "Вход доступен только через Telegram"
        : status === "error"
        ? error ?? "Не удалось проверить авторизацию"
        : undefined

    return (
      <main className={styles.authLoader}>
        <Loading message={message}>
          {status === "error" && (
            <button type="button" onClick={() => void retry()}>Повторить</button>
          )}
        </Loading>
      </main>
    )
  }

  return <Outlet />
}

// Подключает браузерные маршруты и общие данные каталога и отслеживаний.
export default function RootRouter() {
  return (
    <BrowserRouter>
      <CatalogProvider>
        <TrackingStateProvider>
          <Routes>
            <Route element={<AuthGate />}>
              <Route path="*" element={<RoutedViews />} />
            </Route>
          </Routes>
        </TrackingStateProvider>
      </CatalogProvider>
    </BrowserRouter>
  )
}

// Открывает товар поверх текущего маршрута и сохраняет экран под ним.
function RoutedViews() {
  const location = useLocation()
  const reduceMotion = useReducedMotion()
  const openerRef = useRef<HTMLElement | null>(null)
  const productOverlayRef = useRef<HTMLDivElement>(null)
  const [overlayPresent, setOverlayPresent] = useState(false)
  const backgroundLocation = (location.state as ProductBackgroundState | null)?.backgroundLocation
  const isProductOverlay = useMatch("/products/:productId") !== null
  const routeLocation = isProductOverlay ? backgroundLocation : location
  const backgroundInert = isProductOverlay || overlayPresent

  // Блокирует фон и переводит фокус в карточку при её открытии.
  useLayoutEffect(function focusOpenedProduct() {
    if (!isProductOverlay) return
    setOverlayPresent(true)
    productOverlayRef.current?.querySelector<HTMLElement>("button[aria-label='Назад'], [role='heading']")?.focus({ preventScroll: true })
  }, [isProductOverlay, location.pathname])

  // Запоминает последний элемент с фокусом на фоновом экране.
  function rememberOpener(event: FocusEvent<HTMLDivElement>) {
    if (event.currentTarget.contains(event.target)) openerRef.current = event.target
  }

  // Разблокирует фон и возвращает фокус после выхода карточки.
  function restoreFocusAfterProduct() {
    setOverlayPresent(false)
    // Ждёт снятия inert перед восстановлением фокуса.
    requestAnimationFrame(function focusPreviousControl() {
      openerRef.current?.focus({ preventScroll: true })
    })
  }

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
      <AnimatePresence onExitComplete={restoreFocusAfterProduct}>
        {isProductOverlay && (
          <motion.div
            key={location.pathname}
            ref={productOverlayRef}
            className={styles.productOverlay}
            data-product-overlay="true"
            initial={{ y: reduceMotion ? 0 : "100%" }}
            animate={{ y: 0 }}
            exit={{ y: reduceMotion ? 0 : "100%" }}
            transition={{ duration: reduceMotion ? 0 : 0.32, ease: [0.22, 1, 0.36, 1] }}
          >
            <Routes location={location}>
              <Route path="/products/:productId" element={<ProductPage />} />
            </Routes>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  )
}
