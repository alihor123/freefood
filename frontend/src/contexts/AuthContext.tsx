import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { useToast } from "./ToastContext"
import { Api, ApiError, TelegramAuthRequiredError, subscribeApiUnavailable } from "../services/api"
import { getTelegramInitData, waitForTelegram } from "../services/helpers"
import { parseApiResponse } from "../services/response"
import { authUserSchema, type AuthUser } from "../services/authSchema"

export type AuthStatus = "loading" | "authenticated" | "telegram-required" | "error" | "reconnecting"

type AuthState = {
  status: AuthStatus
  user: AuthUser | null
  error: string | null
}

type AuthContextValue = AuthState & {
  // Адрес загруженного аватара, null пока фото нет или оно не загрузилось.
  avatarUrl: string | null
  savingNotifications: boolean
  toggleNotifications: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)
const loadingState: AuthState = { status: "loading", user: null, error: null }
let authRequest: Promise<AuthState> | null = null
// При переподключении проверяем текущую сессию, если запуск уже подтверждён.
let launchValidated = false

// Проверяет initData при каждом запуске, даже если браузер сохранил cookie.
async function getSessionUser(): Promise<AuthUser> {
  if (!launchValidated) {
    if (!getTelegramInitData()) await waitForTelegram()
    await Api.loginWithTelegram()
  }
  const response = await Api.fetchGet("/api/auth/me")
  const user = await parseApiResponse(response, authUserSchema)
  launchValidated = true
  return user
}

// Общий запрос сохраняет единый результат при повторном запуске эффекта в Strict Mode.
function loadAuth(): Promise<AuthState> {
  if (!authRequest) authRequest = loadAuthRequest()
  return authRequest
}

// Преобразует результат проверки и освобождает общий запрос после завершения.
async function loadAuthRequest(): Promise<AuthState> {
  try {
    const user = await getSessionUser()
    return { status: "authenticated", user, error: null }
  } catch (error) {
    if (error instanceof TelegramAuthRequiredError) {
      return { status: "telegram-required", user: null, error: error.message }
    }
    const interrupted = error instanceof DOMException && error.name === "AbortError"
    const recoverable = interrupted || (error instanceof ApiError && (
      error.status === "network" || error.status === 502 || error.status === 503 || error.status === 504
    ))

    return {
      status: recoverable ? "reconnecting" : "error",
      user: null,
      error: error instanceof ApiError ? error.message : "Не удалось проверить авторизацию"
    }
  } finally {
    authRequest = null
  }
}

// Поддерживает состояние сессии, повторный вход и уведомления об ошибках.
export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState(loadingState)
  const [avatarUrl, setAvatarUrl] = useState<string | null>(null)
  const [savingNotifications, setSavingNotifications] = useState(false)
  const notificationsRequest = useRef(false)
  const stateRef = useRef(state)
  const requestInProgress = useRef(false)
  const retryTimer = useRef<number | null>(null)
  const attemptRef = useRef(0)
  // Ограничивает автоматические повторы непредвиденной ошибки одной серией.
  const unexpectedErrors = useRef(0)
  const lastToastKey = useRef("")
  const dismissAuthToast = useRef<(() => void) | undefined>(undefined)
  const { showToast } = useToast()

  // Показываем одно уведомление на эпизод: таймерные повторы не должны спамить пользователя.
  const runAuth = useCallback(async function runAuth() {
    if (requestInProgress.current) return
    if (stateRef.current.status === "error") {
      stateRef.current = loadingState
      setState(loadingState)
    }
    requestInProgress.current = true
    const attempt = ++attemptRef.current
    if (retryTimer.current !== null) {
      window.clearTimeout(retryTimer.current)
      retryTimer.current = null
    }
    const result = await loadAuth()
    if (attempt !== attemptRef.current) return
    requestInProgress.current = false
    stateRef.current = result
    setState(result)

    if (result.status === "authenticated" || result.status === "telegram-required") {
      unexpectedErrors.current = 0
      lastToastKey.current = ""
      dismissAuthToast.current?.()
      dismissAuthToast.current = undefined
      return
    }

    const toastKey = `${result.status}:${result.error}`
    if (toastKey !== lastToastKey.current) {
      dismissAuthToast.current = showToast({
        type: "error",
        message: result.error ?? "Не удалось проверить авторизацию",
        persistent: true
      })
      lastToastKey.current = toastKey
    }

    if (result.status === "error") unexpectedErrors.current += 1
    if (result.status === "reconnecting" || (result.status === "error" && unexpectedErrors.current <= 2)) {
      // Новый запрос запускается только после завершения предыдущего, затем выдерживается пауза 5 секунд.
      retryTimer.current = window.setTimeout(function retryAuth() {
        retryTimer.current = null
        void runAuth()
      }, 5000)
    }
  }, [showToast])

  // Сохраняет обновлённые данные пользователя.
  function updateUser(user: AuthUser) {
    const next: AuthState = { status: "authenticated", user, error: null }
    stateRef.current = next
    setState(next)
  }

  // Переключает уведомления сразу и возвращает прежнее значение при ошибке.
  async function toggleNotifications() {
    const { user } = stateRef.current
    if (!user || notificationsRequest.current) return

    notificationsRequest.current = true
    setSavingNotifications(true)
    const enabled = !user.telegram_notifications_enabled
    updateUser({ ...user, telegram_notifications_enabled: enabled })

    try {
      const response = await Api.fetchPatch("/api/auth/me", { telegram_notifications_enabled: enabled })
      const updatedUser = await parseApiResponse(response, authUserSchema)
      if (stateRef.current.user?.id === user.id) updateUser(updatedUser)
    } catch {
      const current = stateRef.current.user
      if (current?.id === user.id) {
        updateUser({ ...current, telegram_notifications_enabled: user.telegram_notifications_enabled })
      }
      showToast({ type: "error", message: "Не удалось сохранить настройку" })
    } finally {
      notificationsRequest.current = false
      setSavingNotifications(false)
    }
  }

  const userId = state.user?.id
  const hasAvatar = state.user?.has_avatar ?? false

  // Загружает аватар один раз на пользователя, чтобы профиль не запрашивал его при каждом открытии.
  useEffect(function loadAvatar() {
    if (userId === undefined || !hasAvatar) return
    const controller = new AbortController()
    let url: string | null = null

    Api.fetchGet("/api/auth/avatar", {}, false, true, controller.signal)
      .then((response) => response.blob())
      .then(function saveAvatar(blob) {
        url = URL.createObjectURL(blob)
        setAvatarUrl(url)
      })
      // Без фото профиль покажет инициалы.
      .catch(() => undefined)

    return function releaseAvatar() {
      controller.abort()
      if (url) URL.revokeObjectURL(url)
      setAvatarUrl(null)
    }
  }, [userId, hasAvatar])

  // Запускает начальную проверку и подписывается на недоступность API.
  useEffect(function initializeAuth() {
    void runAuth()
    // Блокирует весь интерфейс после отказа повторного Telegram-входа.
    function handleTelegramAuthRequired() {
      launchValidated = false
      const next: AuthState = {
        status: "telegram-required",
        user: null,
        error: "Вход доступен только через Telegram"
      }
      stateRef.current = next
      setState(next)
    }
    window.addEventListener("telegram-auth-required", handleTelegramAuthRequired)
    // Не ждёт очередного таймера, когда сеть или окно снова доступны.
    function checkAfterReconnect() {
      if (document.visibilityState === "hidden") return
      unexpectedErrors.current = 0
      if (stateRef.current.status === "reconnecting" || stateRef.current.status === "error") void runAuth()
    }
    window.addEventListener("online", checkAfterReconnect)
    document.addEventListener("visibilitychange", checkAfterReconnect)
    // Перепроверяет сессию, когда обычный запрос обнаруживает недоступность API.
    const unsubscribe = subscribeApiUnavailable(function handleApiUnavailable() {
      if (stateRef.current.status === "authenticated") {
        void runAuth()
      }
    })

    // Снимает подписку и инвалидирует незавершённую проверку сессии.
    return function cleanAuthCheck() {
      unsubscribe()
      window.removeEventListener("telegram-auth-required", handleTelegramAuthRequired)
      window.removeEventListener("online", checkAfterReconnect)
      document.removeEventListener("visibilitychange", checkAfterReconnect)
      attemptRef.current += 1
      requestInProgress.current = false
      if (retryTimer.current !== null) {
        window.clearTimeout(retryTimer.current)
        retryTimer.current = null
      }
    }
  }, [runAuth])

  return <AuthContext.Provider value={{ ...state, avatarUrl, savingNotifications, toggleNotifications }}>{children}</AuthContext.Provider>
}

// Возвращает текущую сессию и действия авторизации.
export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error("useAuth must be used within AuthProvider")
  return context
}
