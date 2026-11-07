import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import styles from "./ToastProvider.module.css"

type Toast = {
  message: string
  type?: "neutral" | "success" | "error"
  duration?: number
}

type ToastContextValue = {
  showToast: (toast: Toast) => void
  closeToast: () => void
}

const ToastContext = createContext<ToastContextValue | null>(null)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<Toast | null>(null)
  const closeTimer = useRef<number | undefined>(undefined)

  const closeToast = useCallback(() => {
    window.clearTimeout(closeTimer.current)
    setToast(null)
  }, [])

  const showToast = useCallback((nextToast: Toast) => {
    // Предыдущее уведомление не должно закрыть новое своим таймером.
    window.clearTimeout(closeTimer.current)
    setToast(nextToast)
    closeTimer.current = window.setTimeout(closeToast, nextToast.duration ?? 3000)
  }, [closeToast])

  useEffect(() => () => window.clearTimeout(closeTimer.current), [])

  return (
    <ToastContext.Provider value={{ showToast, closeToast }}>
      {children}
      {createPortal(
        <div className={styles.viewport} role="status" aria-atomic="true">
          {toast && (
            <div className={`${styles.toast} ${styles[toast.type ?? "neutral"]}`}>
              {toast.message}
            </div>
          )}
        </div>,
        document.body,
      )}
    </ToastContext.Provider>
  )
}

export function useToast() {
  const context = useContext(ToastContext)
  if (!context) throw new Error("useToast нужно вызывать внутри ToastProvider")
  return context
}
