import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"
import { Api, ApiError } from "../../services/api"
import { parseApiResponse, throwApiResponseError } from "../../services/response"
import { getTelegramInitData, waitForTelegram } from "../../services/telegram"
import { authUserSchema, telegramAuthResponseSchema, type AuthUser } from "./authSchema"

export type AuthStatus = "loading" | "authenticated" | "guest" | "error"

type AuthState = {
  status: AuthStatus
  user: AuthUser | null
  error: string | null
}

type AuthContextValue = AuthState & { retry: () => Promise<void> }

const AuthContext = createContext<AuthContextValue | null>(null)
const loadingState: AuthState = { status: "loading", user: null, error: null }
let authRequest: Promise<AuthState> | null = null

async function getSessionUser(): Promise<AuthUser | null> {
  try {
    try {
      const response = await Api.fetchGet("/api/auth/me")
      return await parseApiResponse(response, authUserSchema)
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) throw error
    }

    if (!getTelegramInitData()) await waitForTelegram()
    const initData = getTelegramInitData()
    if (!initData) return null

    const response = await Api.fetchPost("/api/auth/telegram", { init_data: initData }, {
      401: "Данные Telegram недействительны или устарели. Откройте приложение заново через Telegram"
    }, false, false)
    const data = await parseApiResponse(response, telegramAuthResponseSchema)
    return data.user
  } catch (error) {
    throwApiResponseError(error)
  }
}

function loadAuth() {
  if (!authRequest) {
    authRequest = getSessionUser()
      .then<AuthState>((user) => ({ status: user ? "authenticated" : "guest", user, error: null }))
      .catch((error: unknown): AuthState => ({
        status: "error",
        user: null,
        error: error instanceof ApiError ? error.message : "Не удалось проверить авторизацию"
      }))
      .finally(() => {
        authRequest = null
      })
  }

  return authRequest
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState(loadingState)

  const retry = useCallback(async () => {
    setState(loadingState)
    setState(await loadAuth())
  }, [])

  useEffect(() => {
    let active = true
    loadAuth().then(result => {
      if (active) setState(result)
    })

    return () => {
      active = false
    }
  }, [])

  return <AuthContext.Provider value={{ ...state, retry }}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error("useAuth must be used within AuthProvider")
  return context
}
