import { StrictMode, useEffect } from "react"
import { createRoot } from "react-dom/client"
import RootRouter from "./RootRouter"
import { ToastProvider } from "./contexts/ToastContext"
import { AuthProvider } from "./contexts/AuthContext"
import { NotificationsProvider } from "./contexts/NotificationsContext"
import { telegramWebAppReady, vkWebAppReady, waitForTelegram } from "./services/helpers"
import { getPlatform, normalizeLaunchRoute } from "./services/platform"
import "./index.css"

// Собирает провайдеры приложения и сообщает Telegram о готовности интерфейса.
function Main() {
  // Ждёт загрузки Telegram SDK после первого рендера.
  useEffect(function notifyTelegramWhenReady() {
    vkWebAppReady()
    // Сообщает Telegram о готовности после появления SDK или истечения ожидания.
    async function notifyReady() {
      if (getPlatform() === "telegram") await waitForTelegram()
      telegramWebAppReady()
    }

    void notifyReady()
  }, [])

  return (
    <StrictMode>
      <ToastProvider>
        <AuthProvider>
          <NotificationsProvider>
            <RootRouter />
          </NotificationsProvider>
        </AuthProvider>
      </ToastProvider>
    </StrictMode>
  )
}

const rootElement = document.getElementById("root")

if (rootElement) {
  normalizeLaunchRoute()
  createRoot(rootElement).render(<Main />)
}
