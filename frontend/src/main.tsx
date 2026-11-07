import { StrictMode, useEffect } from "react"
import { createRoot } from "react-dom/client"
import RootRouter from "./RootRouter"
import { ToastProvider } from "./components/Toast/ToastProvider"
import { AuthProvider } from "./features/auth/AuthProvider"
import { telegramWebAppReady, waitForTelegram } from "./services/telegram"
import "./index.css"

function Main() {
  useEffect(() => {
    void waitForTelegram().then(telegramWebAppReady)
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
