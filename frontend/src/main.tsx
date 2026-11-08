import { StrictMode, useEffect } from "react"
import { createRoot } from "react-dom/client"
import RootRouter from "./RootRouter"
import { ToastProvider } from "./contexts/ToastContext"
import { AuthProvider } from "./contexts/AuthContext"
import { telegramWebAppReady, waitForTelegram } from "./services/helpers"
import "./index.css"

// Собирает провайдеры приложения и сообщает Telegram о готовности интерфейса.
function Main() {
  // Ждёт загрузки Telegram SDK после первого рендера.
  useEffect(function notifyTelegramWhenReady() {
    // Сообщает Telegram о готовности после появления SDK или истечения ожидания.
    async function notifyReady() {
      await waitForTelegram()
      telegramWebAppReady()
    }

    void notifyReady()
  }, [])

  return (
    <StrictMode>
      <ToastProvider>
        <AuthProvider>
          <RootRouter />
        </AuthProvider>
      </ToastProvider>
    </StrictMode>
  )
}

const rootElement = document.getElementById("root")

if (rootElement) {
  createRoot(rootElement).render(<Main />)
}
