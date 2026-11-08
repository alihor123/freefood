import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { AnimatePresence, motion, useReducedMotion } from "framer-motion"
import styles from "../components/Toast/ToastProvider.module.css"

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

type ActiveToast = {
  id: number
  value: Toast
}

const ToastContext = createContext<ToastContextValue | null>(null)

// Показывает уведомления поверх приложения и управляет их временем показа.
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<ActiveToast | null>(null)
  const closeTimer = useRef<number | undefined>(undefined)
  const nextToastId = useRef(0)
  const activeToast = useRef<number | undefined>(undefined)
  const prefersReducedMotion = useReducedMotion()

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
    const id = ++nextToastId.current
    activeToast.current = id
    setToast({ id, value: nextToast })
    closeTimer.current = nextToast.persistent
      ? undefined
      : window.setTimeout(closeToast, nextToast.duration ?? 3000)

    // Закрываем только это уведомление, если его ещё не заменило другое.
    return function dismissCurrentToast() {
      if (activeToast.current === id) closeToast()
    }
  }, [closeToast])

  // Регистрирует очистку таймера тоста.
  useEffect(function cleanToastTimer() {
    // Очищает таймер при размонтировании провайдера.
    return function clearToastTimer() {
      window.clearTimeout(closeTimer.current)
    }
  }, [])

  return (
    <ToastContext.Provider value={{ showToast, closeToast }}>
      {children}
      {createPortal(
        <div className={styles.viewport} role="status" aria-atomic="true">
          <AnimatePresence mode="wait">
            {toast && (
              <motion.div
                key={toast.id}
                className={`${styles.toast} ${toast.value.type === "error" ? styles.error : styles.neutral}`}
                initial={{ opacity: 0, y: prefersReducedMotion ? 0 : 15, scale: prefersReducedMotion ? 1 : 0.96 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: prefersReducedMotion ? 0 : 15, scale: prefersReducedMotion ? 1 : 0.96 }}
                transition={{ duration: prefersReducedMotion ? 0 : 0.6, ease: [0.22, 1, 0.36, 1] }}
              >
                {toast.value.message}
              </motion.div>
            )}
          </AnimatePresence>
        </div>,
        document.body,
      )}
    </ToastContext.Provider>
  )
}

// Возвращает действия для показа и закрытия уведомлений.
export function useToast() {
  const context = useContext(ToastContext)
  if (!context) throw new Error("useToast нужно вызывать внутри ToastProvider")
  return context
}
