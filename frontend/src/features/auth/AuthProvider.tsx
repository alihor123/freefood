import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { useToast } from "../../components/Toast/ToastProvider"
import { Api, ApiError, subscribeApiUnavailable } from "../../services/api"
import { getTelegramInitData, waitForTelegram } from "../../services/helpers"
import { parseApiResponse, throwApiResponseError } from "../../services/response"
import { authUserSchema, telegramAuthResponseSchema, type AuthUser } from "./authSchema"

export type AuthStatus = "loading" | "authenticated" | "guest" | "error" | "reconnecting"

type AuthState = {
  status: AuthStatus
  user: AuthUser | null
  error: string | null
}

type AuthContextValue = AuthState & {
  avatarVersion: number
  retry: () => Promise<void>
  updateUser: (user: AuthUser) => void
}

const AuthContext = createContext<AuthContextValue | null>(null)
const loadingState: AuthState = { status: "loading", user: null, error: null }
let authRequest: Promise<AuthState> | null = null
let telegramAuthSucceeded = false

// Сначала восстанавливаем сессию, затем пробуем вход по данным Telegram.
async function getSessionUser(): Promise<AuthUser | null> {
  let sessionUser: AuthUser | null = null
  try {
    try {
      const response = await Api.fetchGet("/api/auth/me")
      sessionUser = await parseApiResponse(response, authUserSchema)
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) throw error
    }

    if (!getTelegramInitData()) await waitForTelegram()
    const initData = getTelegramInitData()
    if (!initData || (sessionUser && telegramAuthSucceeded)) return sessionUser

    try {
      const response = await Api.fetchPost("/api/auth/telegram", { init_data: initData }, {
        401: "Данные Telegram недействительны или устарели. Откройте приложение заново через Telegram"
      }, false, false)
      const data = await parseApiResponse(response, telegramAuthResponseSchema)
      telegramAuthSucceeded = true
      return data.user
    } catch (error) {
      // Устаревшие initData не должны выкидывать пользователя с действующей cookie-сессией.
      if (sessionUser && error instanceof ApiError && error.status === 401) return sessionUser
      throw error
    }
  } catch (error) {
    throwApiResponseError(error)
  }
}

// Общий запрос сохраняет единый результат при повторном запуске эффекта в Strict Mode.
function loadAuth() {
  if (!authRequest) {
    authRequest = getSessionUser()
      .then<AuthState>(function createAuthState(user) {
        return { status: user ? "authenticated" : "guest", user, error: null }
      })
      .catch(function handleAuthError(error: unknown): AuthState {
        const recoverable = error instanceof ApiError && (
          error.status === "network" || error.status === 502 || error.status === 503 || error.status === 504
        )

        return {
          status: recoverable ? "reconnecting" : "error",
          user: null,
          error: error instanceof ApiError ? error.message : "Не удалось проверить авторизацию"
        }
      })
      .finally(function clearAuthRequest() {
        authRequest = null
      })
  }

  return authRequest
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState(loadingState)
  const [avatarVersion, setAvatarVersion] = useState(function getInitialAvatarVersion() {
    return Date.now()
  })
  const stateRef = useRef(state)
  const requestInProgress = useRef(false)
  const retryTimer = useRef<number | null>(null)
  const attemptRef = useRef(0)
  const lastToastKey = useRef("")
  const dismissAuthToast = useRef<(() => void) | undefined>(undefined)
  const { showToast } = useToast()

  // Показываем одно уведомление на эпизод: таймерные повторы не должны спамить пользователя.
  const runAuth = useCallback(async function runAuth(manual = false) {
    if (requestInProgress.current) return
    requestInProgress.current = true
    const attempt = ++attemptRef.current
    if (retryTimer.current !== null) {
      window.clearTimeout(retryTimer.current)
      retryTimer.current = null
    }
    if (manual) setState({ status: "reconnecting", user: null, error: null })

    const result = await loadAuth()
    if (attempt !== attemptRef.current) return
    requestInProgress.current = false
    stateRef.current = result
    setState(result)

    if (result.status === "authenticated" || result.status === "guest") {
      lastToastKey.current = ""
      dismissAuthToast.current?.()
      dismissAuthToast.current = undefined
      return
    }

    const toastKey = `${result.status}:${result.error}`
    if (manual || toastKey !== lastToastKey.current) {
      dismissAuthToast.current = showToast({
        type: "error",
        message: result.error ?? "Не удалось проверить авторизацию",
        persistent: true
      })
      lastToastKey.current = toastKey
    }

    if (result.status === "reconnecting") {
      // Новый запрос запускается только после завершения предыдущего, затем выдерживается пауза 5 секунд.
      retryTimer.current = window.setTimeout(function retryAuth() {
        retryTimer.current = null
        void runAuth()
      }, 5000)
    }
  }, [showToast])

  // Ручной повтор обходит таймер и может снова показать ошибку.
  const retry = useCallback(async function retryAuthManually() {
    await runAuth(true)
  }, [runAuth])

  const updateUser = useCallback(function updateAuthenticatedUser(user: AuthUser) {
    const next: AuthState = { status: "authenticated", user, error: null }
    stateRef.current = next
    setState(next)
    setAvatarVersion(Date.now())
  }, [])

  useEffect(function initializeAuth() {
    void runAuth()
    const unsubscribe = subscribeApiUnavailable(function handleApiUnavailable() {
      if (stateRef.current.status === "authenticated" || stateRef.current.status === "guest") {
        void runAuth()
      }
    })

    return () => {
      unsubscribe()
      attemptRef.current += 1
      requestInProgress.current = false
      if (retryTimer.current !== null) {
        window.clearTimeout(retryTimer.current)
        retryTimer.current = null
      }
    }
  }, [runAuth])

  return <AuthContext.Provider value={{ ...state, avatarVersion, retry, updateUser }}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error("useAuth must be used within AuthProvider")
  return context
}
