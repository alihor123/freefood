import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { useToast } from "./ToastContext"
import { Api, ApiError, RegistrationRequiredError, PlatformAuthRequiredError, subscribeApiUnavailable } from "../services/api"
import { getTelegramInitData, waitForTelegram } from "../services/helpers"
import { getPlatform } from "../services/platform"
import { requestVkMessagesPermission } from "../services/helpers"
import { parseApiResponse } from "../services/response"
import { authUserSchema, type AuthUser, type RegistrationInfo } from "../services/authSchema"

export type AuthStatus = "loading" | "authenticated" | "registration" | "telegram-required" | "error" | "reconnecting"

type AuthState = {
  status: AuthStatus
  user: AuthUser | null
  error: string | null
  registration: RegistrationInfo | null
}

type AuthContextValue = AuthState & {
  // Адрес загруженного аватара, null пока фото нет или оно не загрузилось.
  avatarUrl: string | null
  savingNotifications: boolean
  toggleNotifications: () => Promise<void>
  completeRegistration: (user: AuthUser) => void
}

const AuthContext = createContext<AuthContextValue | null>(null)
const loadingState: AuthState = { status: "loading", user: null, error: null, registration: null }
let authRequest: Promise<AuthState> | null = null
// При переподключении проверяем текущую сессию, если запуск уже подтверждён.
let launchValidated = false

// Запрашивает разрешение VK и сохраняет его результат в настройке уведомлений.
async function requestAndSaveVkNotifications(groupId: number | null | undefined): Promise<AuthUser> {
  const enabled = await requestVkMessagesPermission(groupId)
  const response = await Api.fetchPatch("/api/auth/me", { notifications_enabled: enabled })
  return parseApiResponse(response, authUserSchema)
}

// Проверяет initData при каждом запуске, даже если браузер сохранил cookie.
async function getSessionUser(): Promise<AuthUser> {
  const firstAuthentication = !launchValidated
  if (firstAuthentication) {
    if (getPlatform() === "telegram" && !getTelegramInitData()) await waitForTelegram()
    await Api.loginWithPlatform()
  }
  const response = await Api.fetchGet("/api/auth/me")
  let user = await parseApiResponse(response, authUserSchema)
  launchValidated = true
  if (!user.onboarding_completed) {
    const registration = {
      needs_registration: true as const,
      city: user.city ?? null,
      limit: user.favorite_locations_limit
    }
    throw new RegistrationRequiredError(registration)
  }
  if (firstAuthentication && user.platform === "vk") {
    try {
      user = await requestAndSaveVkNotifications(user.vk_group_id)
    } catch {
      // Сбой сохранения настройки не отменяет уже подтверждённый вход.
    }
  }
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
    return { status: "authenticated", user, error: null, registration: null }
  } catch (error) {
    if (error instanceof RegistrationRequiredError) {
      return { status: "registration", user: null, error: null, registration: error.registration }
    }
    if (error instanceof PlatformAuthRequiredError) {
      return { status: "telegram-required", user: null, error: error.message, registration: null }
    }
    const interrupted = error instanceof DOMException && error.name === "AbortError"
    const recoverable = interrupted || (error instanceof ApiError && (
      error.status === "network" || error.status === 502 || error.status === 503 || error.status === 504
    ))

    return {
      status: recoverable ? "reconnecting" : "error",
      user: null,
      error: error instanceof ApiError ? error.message : "Не удалось проверить авторизацию",
      registration: null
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

    if (result.status === "authenticated" || result.status === "telegram-required" || result.status === "registration") {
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
    const next: AuthState = { status: "authenticated", user, error: null, registration: null }
    stateRef.current = next
    setState(next)
  }

  // Завершает локальную регистрацию и открывает основные маршруты.
  function completeRegistration(user: AuthUser) {
    launchValidated = true
    updateUser({ ...user, onboarding_completed: true })
  }

  // Переключает уведомления сразу и возвращает прежнее значение при ошибке.
  async function toggleNotifications() {
    const { user } = stateRef.current
    if (!user || notificationsRequest.current) return

    notificationsRequest.current = true
    setSavingNotifications(true)
    const enabled = !user.notifications_enabled
    updateUser({ ...user, notifications_enabled: enabled })

    try {
      if (enabled && user.platform === "vk") {
        const updatedUser = await requestAndSaveVkNotifications(user.vk_group_id)
        if (stateRef.current.user?.id === user.id) updateUser(updatedUser)
        return
      }
      const response = await Api.fetchPatch("/api/auth/me", { notifications_enabled: enabled })
      const updatedUser = await parseApiResponse(response, authUserSchema)
      if (stateRef.current.user?.id === user.id) updateUser(updatedUser)
    } catch {
      const current = stateRef.current.user
      if (current?.id === user.id) {
        updateUser({ ...current, notifications_enabled: user.notifications_enabled })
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
    let active = true
    let url: string | null = null

    Api.fetchGet("/api/auth/avatar")
      .then((response) => response.blob())
      .then(function saveAvatar(blob) {
        if (!active) return
        url = URL.createObjectURL(blob)
        setAvatarUrl(url)
      })
      // Без фото профиль покажет инициалы.
      .catch(() => undefined)

    return function releaseAvatar() {
      active = false
      if (url) URL.revokeObjectURL(url)
      setAvatarUrl(null)
    }
  }, [userId, hasAvatar])

  // Запускает начальную проверку и подписывается на недоступность API.
  useEffect(function initializeAuth() {
    void runAuth()
    // Блокирует весь интерфейс после отказа повторного Telegram-входа.
    function handlePlatformAuthRequired() {
      launchValidated = false
      const next: AuthState = {
        status: "telegram-required",
        user: null,
        error: "Вход доступен только через Telegram или VK",
        registration: null
      }
      stateRef.current = next
      setState(next)
    }
    // Переводит приложение на регистрацию, включая ответ входа при восстановлении сессии.
    function handleRegistrationRequired(event: Event) {
      const registration = (event as CustomEvent<RegistrationInfo>).detail
      const next: AuthState = { status: "registration", user: null, error: null, registration }
      stateRef.current = next
      setState(next)
    }
    window.addEventListener("registration-required", handleRegistrationRequired)
    window.addEventListener("platform-auth-required", handlePlatformAuthRequired)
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
      window.removeEventListener("platform-auth-required", handlePlatformAuthRequired)
      window.removeEventListener("registration-required", handleRegistrationRequired)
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

  return <AuthContext.Provider value={{ ...state, avatarUrl, savingNotifications, toggleNotifications, completeRegistration }}>{children}</AuthContext.Provider>
}

// Возвращает текущую сессию и действия авторизации.
export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error("useAuth must be used within AuthProvider")
  return context
}
