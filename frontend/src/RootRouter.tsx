import { AnimatePresence, motion, useReducedMotion } from "framer-motion"
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation, useMatch } from "react-router-dom"
import { useLayoutEffect, useRef, useState, type FocusEvent } from "react"
import Loading from "./components/Loading/Loading"
import { useAuth } from "./features/auth/AuthProvider"
import AppLayout from "./layouts/AppLayout/AppLayout"
import CatalogPage from "./pages/CatalogPage/CatalogPage"
import ProductPage from "./pages/ProductPage/ProductPage"
import ProfilePage from "./pages/ProfilePage/ProfilePage"
import TrackingPage from "./pages/TrackingPage/TrackingPage"
import { CatalogProvider } from "./pages/CatalogPage/CatalogContext"
import { TrackingStateProvider } from "./features/tracking/TrackingState"
import styles from "./RootRouter.module.css"

type ProductBackgroundState = { backgroundLocation?: ReturnType<typeof useLocation> }

function AuthGate() {
  const { status, error, retry } = useAuth()

  if (status === "loading" || status === "reconnecting" || status === "error") {
    const message = status === "reconnecting"
      ? "Ждём восстановления соединения…"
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

  useLayoutEffect(() => {
    if (!isProductOverlay) return
    setOverlayPresent(true)
    productOverlayRef.current?.querySelector<HTMLElement>("button[aria-label='Назад'], [role='heading']")?.focus({ preventScroll: true })
  }, [isProductOverlay, location.pathname])

  function rememberOpener(event: FocusEvent<HTMLDivElement>) {
    if (event.currentTarget.contains(event.target)) openerRef.current = event.target
  }

  function restoreFocusAfterProduct() {
    setOverlayPresent(false)
    requestAnimationFrame(() => openerRef.current?.focus({ preventScroll: true }))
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
