import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import styles from "./ToastProvider.module.css"

type Toast = {
  message: string
  type?: "neutral" | "success" | "error"
  duration?: number
  persistent?: boolean
}

type ToastRequest = Toast | { clear: true }

type ToastContextValue = {
  showToast: (toast: ToastRequest) => (() => void) | undefined
  closeToast: () => void
}

const ToastContext = createContext<ToastContextValue | null>(null)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<Toast | null>(null)
  const closeTimer = useRef<number | undefined>(undefined)
  const activeToast = useRef<symbol | undefined>(undefined)

  // Сбрасывает текущее уведомление вместе с таймером.
  const closeToast = useCallback(function closeToast() {
    window.clearTimeout(closeTimer.current)
    closeTimer.current = undefined
    activeToast.current = undefined
    setToast(null)
  }, [])

  // Новый тост заменяет старый. Постоянный тост не запускает таймер.
  const showToast = useCallback(function showToast(nextToast: ToastRequest) {
    if ("clear" in nextToast) {
      closeToast()
      return
    }

    window.clearTimeout(closeTimer.current)
    const id = Symbol()
    activeToast.current = id
    setToast(nextToast)
    closeTimer.current = nextToast.persistent
      ? undefined
      : window.setTimeout(closeToast, nextToast.duration ?? 3000)

    // Закрываем только это уведомление, если его ещё не заменило другое.
    return () => {
      if (activeToast.current === id) closeToast()
    }
  }, [closeToast])

  useEffect(() => () => window.clearTimeout(closeTimer.current), [])

  return (
    <ToastContext.Provider value={{ showToast, closeToast }}>
      {children}
      {createPortal(
        <div className={styles.viewport} role="status" aria-atomic="true">
          {toast && (
            <div className={`${styles.toast} ${toast.type === "error" ? styles.error : styles.neutral}`}>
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
