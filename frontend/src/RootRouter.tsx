import { BrowserRouter, Navigate, Outlet, Route, Routes } from "react-router-dom"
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

function AuthGate() {
  const { status, error, retry } = useAuth()

  if (status === "loading" || status === "reconnecting" || status === "error") {
    const message = status === "reconnecting"
      ? "Ждём восстановления соединения…"
      : status === "error"
        ? error ?? "Не удалось проверить авторизацию"
        : "Проверяем подключение…"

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
              <Route element={<AppLayout />}>
                <Route path="/" element={<CatalogPage />} />
                <Route path="/products/:productId" element={<ProductPage />} />
                <Route path="/tracking" element={<TrackingPage />} />
                <Route path="/profile" element={<ProfilePage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Route>
            </Route>
          </Routes>
        </TrackingStateProvider>
      </CatalogProvider>
    </BrowserRouter>
  )
}
