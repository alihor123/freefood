import { getTelegramInitData } from "./helpers"
import { getPlatform, getVkLaunchParams } from "./platform"
import { registrationSchema, type RegistrationInfo } from "./authSchema"

type ErrorCode =
  | 400 | 401 | 402 | 403 | 404 | 405 | 406 | 407 | 408 | 409
  | 410 | 411 | 412 | 413 | 414 | 415 | 416 | 417 | 418 | 421
  | 422 | 423 | 424 | 425 | 426 | 428 | 429 | 431 | 451 | 500
  | 501 | 502 | 503 | 504 | 505 | 506 | 507 | 508 | 510 | 511

export type Errors = Partial<Record<ErrorCode, string>> & {
  default?: string
  network?: string
}

export class ApiError extends Error {
  status?: number | "network"

  // Сохраняет HTTP-статус, чтобы вызывающий код мог разобрать ошибку.
  constructor(message: string, status?: number | "network") {
    super(message)
    this.name = "ApiError"
    this.status = status
  }
}

export class PlatformAuthRequiredError extends ApiError {
  constructor() {
    super("Вход доступен только через Telegram или VK", 401)
    this.name = "PlatformAuthRequiredError"
  }
}

export class RegistrationRequiredError extends ApiError {
  registration: RegistrationInfo

  // Сохраняет данные для формы регистрации, полученные при входе Telegram.
  constructor(registration: RegistrationInfo) {
    super("Необходимо завершить регистрацию", 202)
    this.name = "RegistrationRequiredError"
    this.registration = registration
  }
}

const defaultErrors: Errors = {
  default: "Не удалось выполнить запрос. Попробуйте позже",
  network: "Не удалось связаться с сервером. Проверьте соединение с интернетом или попробуйте позже",
  400: "Не удалось выполнить запрос. Проверьте данные и попробуйте снова",
  401: "Необходимо повторно войти в систему",
  403: "Недостаточно прав для выполнения этого действия",
  404: "Запрошенные данные не найдены",
  409: "Данные уже изменились или конфликтуют с текущим состоянием",
  422: "Не удалось обработать отправленные данные",
  429: "Слишком много запросов. Попробуйте немного позже",
  500: "На сервере произошла ошибка. Попробуйте позже",
  502: "Не удалось связаться с сервером. Ждём восстановления соединения",
  503: "Сервис временно недоступен. Попробуйте позже",
  504: "Сервер не ответил вовремя. Попробуйте позже",
}

const requestTimeout = 10000
const slowRequestTimeout = 30000
const loginRequestTimeout = 12000
const getRetryDelay = 1000
const unavailableListeners = new Set<() => void>()

// Даёт маршрутам возможность проверить соединение после исчерпания повторов.
export function subscribeApiUnavailable(listener: () => void) {
  unavailableListeners.add(listener)
  // Позволяет маршруту отписаться от уведомлений о недоступности API.
  return function unsubscribeApiUnavailable() {
    unavailableListeners.delete(listener)
  }
}

// Определяет ошибки, после которых приложение проверяет соединение.
function isUnavailable(status: number | "network") {
  return status === "network" || status === 502 || status === 503 || status === 504
}

// Отличает истечение таймаута запроса от остальных ошибок браузера.
function isTimeout(error: unknown) {
  return error instanceof DOMException && (error.name === "TimeoutError" || error.name === "AbortError")
}

// Отменяет запрос по таймеру, включая чтение тела ответа.
function createTimeoutSignal(timeout: number): AbortSignal {
  const controller = new AbortController()
  window.setTimeout(function abortOnTimeout() {
    controller.abort(new DOMException("Истёк таймаут запроса", "TimeoutError"))
  }, timeout)
  return controller.signal
}

// React Aria использует этот метод при работе с клавиатурой.
if (typeof AbortSignal.timeout !== "function") AbortSignal.timeout = createTimeoutSignal

// Освобождает тело неудачного ответа, не задерживая следующую попытку.
async function discardResponseBody(response: Response): Promise<void> {
  try {
    await response.body?.cancel()
  } catch {
    // Ошибка закрытия тела не должна менять результат или повторы запроса.
  }
}

// Даёт GET одну повторную попытку при временном сбое.
async function retryGet(fetchResponse: () => Promise<Response>): Promise<Response> {
  try {
    const response = await fetchResponse()
    if (response.status < 500) return response
    void discardResponseBody(response)
  } catch (error) {
    if (!(error instanceof TypeError) && !isTimeout(error)) throw error
  }

  await new Promise<void>((resolve) => window.setTimeout(resolve, getRetryDelay))
  return fetchResponse()
}

export class Api {
  // Все запросы одной вкладки используют одно восстановление сессии.
  private static recovery: Promise<void> | null = null
  private static sessionVersion = 0
  private static deviceId: string | undefined
  private static accessToken: string | undefined
  private static refreshToken: string | undefined

  // Сохраняет токены только в памяти текущей вкладки.
  static async rememberTokens(response: Response) {
    let result: { access_token?: string; refresh_token?: string } | null = null
    try {
      result = await response.clone().json()
    } catch {
      return
    }
    if (result?.access_token) Api.accessToken = result.access_token
    if (result?.refresh_token) Api.refreshToken = result.refresh_token
  }

  // Добавляет сообщения конкретного запроса к общим текстам ошибок.
  private static getErrorMessage(
    status: number | "network",
    errors: Errors = {},
    errorsReplace = false
  ): string {
    const messages = errorsReplace ? errors : { ...defaultErrors, ...errors }
    return messages[status as keyof Errors] ?? messages.default ?? defaultErrors.default!
  }

  // Переиспользует UUID устройства для входа с того же браузера.
  public static getDeviceId(): string {
    if (Api.deviceId) return Api.deviceId

    const key = "device_id"
    const deviceId = typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : Api.generateFallbackUuid()

    try {
      Api.deviceId = localStorage.getItem(key) || deviceId
      localStorage.setItem(key, Api.deviceId)
    } catch {
      // При отключённом хранилище ID остаётся стабильным до перезагрузки.
      Api.deviceId = deviceId
    }

    return Api.deviceId
  }

  // Запасной UUID для окружений, где нет crypto.randomUUID.
  private static generateFallbackUuid(): string {
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
      const random = Math.floor(Math.random() * 16)
      const value = char === "x" ? random : (random & 0x3) | 0x8
      return value.toString(16)
    })
  }

  // Для FormData браузер сам добавляет Content-Type с границей частей.
  private static getHeaders(requestType: "json" | "file" = "json"): Record<string, string> {
    const headers: Record<string, string> = {
      "X-Device-Id": Api.getDeviceId()
    }

    if (requestType === "json") {
      headers["Content-Type"] = "application/json"
    }
    if (Api.accessToken) headers.Authorization = `Bearer ${Api.accessToken}`

    return headers
  }

  // Отправляет refresh cookie и отличает истёкшую сессию от сбоя сервера.
  private static async runRefresh(): Promise<boolean> {
    const response = await fetch("/api/auth/refresh", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: Api.refreshToken }),
      signal: createTimeoutSignal(slowRequestTimeout)
    })
    if (response.status === 401) return false
    if (!response.ok) {
      throw new ApiError(Api.getErrorMessage(response.status), response.status)
    }
    await Api.rememberTokens(response)
    return true
  }

  // Закрывает интерфейс, когда продолжить работу с текущей сессией нельзя.
  private static requirePlatformLogin(): never {
    window.dispatchEvent(new Event("platform-auth-required"))
    throw new PlatformAuthRequiredError()
  }

  // Начинает вход по подписанным данным Telegram и получает cookies сессии.
  static async loginWithPlatform() {
    const platform = getPlatform()
    if (platform === "vk") {
      try {
        const response = await Api.fetchPost("/api/auth/vk", { init_data: getVkLaunchParams() }, {}, false, false)
        if (response.status === 202) {
          const registration = registrationSchema.parse(await response.json())
          window.dispatchEvent(new CustomEvent("registration-required", { detail: registration }))
          throw new RegistrationRequiredError(registration)
        }
        await Api.rememberTokens(response)
        Api.sessionVersion += 1
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) Api.requirePlatformLogin()
        throw error
      }
      return
    }
    const initData = getTelegramInitData()
    if (!initData) {
      if (platform !== "browser") Api.requirePlatformLogin()
      return Api.loginAsTestUser()
    }
    try {
      const response = await Api.fetchPost("/api/auth/telegram", { init_data: initData }, {}, false, false)
      await Api.rememberTokens(response)
      if (response.status === 202) {
        const registration = registrationSchema.parse(await response.json())
        window.dispatchEvent(new CustomEvent("registration-required", { detail: registration }))
        throw new RegistrationRequiredError(registration)
      }
      Api.sessionVersion += 1
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) Api.requirePlatformLogin()
      throw error
    }
  }

  // Временный вход без Telegram, сервер отвечает 404, пока он выключен.
  private static async loginAsTestUser() {
    try {
      const response = await Api.fetchPost("/api/auth/test-login", {}, {}, false, false)
      await Api.rememberTokens(response)
      Api.sessionVersion += 1
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) Api.requirePlatformLogin()
      throw error
    }
  }

  // При отказе refresh повторяет Telegram-вход тем же способом, что при запуске.
  private static async recoverSession() {
    if (await Api.runRefresh()) Api.sessionVersion += 1
    else await Api.loginWithPlatform()
  }

  // Поздний 401 от предыдущего токена использует уже обновлённые cookies.
  private static async ensureSession(version: number) {
    if (Api.recovery) return Api.recovery
    if (version !== Api.sessionVersion) return
    Api.recovery = Api.recoverSession()
    try {
      await Api.recovery
    } finally {
      Api.recovery = null
    }
  }

  // Отправляет запрос с cookies, таймаутом и одним повтором после обновления сессии.
  private static async request(
    path: string,
    init: RequestInit,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true,
    requestType: "json" | "file" = "json",
    notifyUnavailable = true
  ): Promise<Response> {
    const method = init.method ?? "GET"
    let timeout = method === "POST" || method === "PATCH" ? slowRequestTimeout : requestTimeout
    if (path === "/api/auth/telegram" || path === "/api/auth/test-login") timeout = loginRequestTimeout

    // Добавляет credentials и таймаут к каждой попытке запроса.
    function fetchResponse() {
      return fetch(path, {
        ...init,
        credentials: "same-origin",
        headers: Api.getHeaders(requestType),
        signal: createTimeoutSignal(timeout)
      })
    }
    // Повторяет только GET, сохраняя прежнее поведение остальных методов.
    async function doFetch() {
      return method === "GET" ? retryGet(fetchResponse) : fetchResponse()
    }
    // Преобразует HTTP или сетевую ошибку в пользовательскую ApiError.
    function fail(status: number | "network"): never {
      if (notifyUnavailable && isUnavailable(status) && !path.startsWith("/api/auth/") && !(status === 503 && path.endsWith("/offers/refresh"))) {
        unavailableListeners.forEach((listener) => listener())
      }
      throw new ApiError(Api.getErrorMessage(status, errors, errorsReplace), status)
    }

    const sessionVersion = Api.sessionVersion
    let response: Response
    try {
      response = await doFetch()

      if (withAuth && response.status === 401) {
        await Api.ensureSession(sessionVersion)
        response = await doFetch()
        if (response.status === 401) Api.requirePlatformLogin()
      }
    }
    catch (error) {
      if (isTimeout(error)) fail(504)
      if (error instanceof TypeError) fail("network")
      if (error instanceof ApiError && isUnavailable(error.status ?? 500)) fail(error.status ?? 500)
      throw error
    }

    if (!response.ok) fail(response.status)

    return response
  }

  // Запрашивает данные без тела.
  static async fetchGet(
    path: string,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true,
    notifyUnavailable = true
  ): Promise<Response> {
    return Api.request(path, { method: "GET" }, errors, errorsReplace, withAuth, "json", notifyUnavailable)
  }

  // Отправляет JSON через POST.
  static async fetchPost(
    path: string,
    body: unknown,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true
  ): Promise<Response> {
    return Api.request(path, {
      method: "POST",
      body: JSON.stringify(body)
    }, errors, errorsReplace, withAuth)
  }

  // Отправляет файлы и поля через FormData.
  static async fetchPostFile(
    path: string,
    body: FormData,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true
  ): Promise<Response> {
    return Api.request(path, { method: "POST", body }, errors, errorsReplace, withAuth, "file")
  }

  // Удаляет ресурс по его адресу.
  static async fetchDelete(
    path: string,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true
  ): Promise<Response> {
    return Api.request(path, { method: "DELETE" }, errors, errorsReplace, withAuth)
  }

  // Отправляет полную замену ресурса.
  static async fetchPut(
    path: string,
    body: unknown,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true
  ): Promise<Response> {
    return Api.request(path, {
      method: "PUT",
      body: JSON.stringify(body)
    }, errors, errorsReplace, withAuth)
  }

  // Отправляет только изменённые поля ресурса.
  static async fetchPatch(
    path: string,
    body: unknown,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true
  ): Promise<Response> {
    return Api.request(path, {
      method: "PATCH",
      body: JSON.stringify(body)
    }, errors, errorsReplace, withAuth)
  }
}
