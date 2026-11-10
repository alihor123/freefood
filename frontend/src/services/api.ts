import { getTelegramInitData } from "./helpers"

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

export class TelegramAuthRequiredError extends ApiError {
  constructor() {
    super("Вход доступен только через Telegram", 401)
    this.name = "TelegramAuthRequiredError"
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

// Возвращает причину отмены и на версиях WebKit без signal.reason.
function abortReason(signal: AbortSignal) {
  return signal.reason ?? new DOMException("Запрос отменён", "AbortError")
}

// Проверяет отмену без зависимости от AbortSignal.throwIfAborted().
function checkAborted(signal?: AbortSignal | null) {
  if (signal?.aborted) throw abortReason(signal)
}

// Сохраняет таймаут и внешнюю отмену на старых версиях WebKit.
function createTimedSignal(timeout: number, signal?: AbortSignal | null): AbortSignal {
  if (signal?.aborted) return signal

  const controller = new AbortController()
  // При внешней отмене больше не ждём таймаут.
  function cancelFromCaller() {
    window.clearTimeout(timer)
    if (signal) controller.abort(abortReason(signal))
  }

  // Таймер действует и во время чтения тела ответа.
  const timer = window.setTimeout(function expire() {
    signal?.removeEventListener("abort", cancelFromCaller)
    controller.abort(new DOMException("Истёк таймаут запроса", "TimeoutError"))
  }, timeout)
  signal?.addEventListener("abort", cancelFromCaller, { once: true })
  return controller.signal
}

// React Aria тоже использует этот метод при открытии экранной клавиатуры.
if (typeof AbortSignal.timeout !== "function") AbortSignal.timeout = createTimedSignal

// Объединяет таймаут и внешний сигнал, если он передан.
function createRequestSignal(timeout: number, signal?: AbortSignal | null): AbortSignal {
  if (!signal) return AbortSignal.timeout(timeout)
  if (typeof AbortSignal.any !== "function") return createTimedSignal(timeout, signal)
  return AbortSignal.any([signal, AbortSignal.timeout(timeout)])
}

// При отмене запроса не ждём таймер до следующей попытки.
function waitForRetry(delay: number, signal?: AbortSignal | null) {
  checkAborted(signal)
  return new Promise<void>((resolve, reject) => {
    // Останавливает ожидание, если пользователь отменил запрос.
    function abort() {
      window.clearTimeout(timer)
      if (signal) reject(abortReason(signal))
    }
    const timer = window.setTimeout(() => {
      signal?.removeEventListener("abort", abort)
      resolve()
    }, delay)
    signal?.addEventListener("abort", abort, { once: true })
  })
}

// Освобождает тело неудачного ответа, не задерживая следующую попытку.
async function discardResponseBody(response: Response): Promise<void> {
  try {
    await response.body?.cancel()
  } catch {
    // Ошибка закрытия тела не должна менять результат или повторы запроса.
  }
}

// Даёт GET одну повторную попытку при временном сбое.
async function retryGet(fetchResponse: () => Promise<Response>, signal?: AbortSignal | null): Promise<Response> {
  try {
    const response = await fetchResponse()
    if (response.status < 500) return response
    void discardResponseBody(response)
  } catch (error) {
    checkAborted(signal)
    if (!(error instanceof TypeError) && !isTimeout(error)) throw error
  }

  await waitForRetry(getRetryDelay, signal)
  return fetchResponse()
}

export class Api {
  // Все запросы одной вкладки используют одно восстановление сессии.
  private static recovery: Promise<void> | null = null
  private static sessionVersion = 0
  private static deviceId: string | undefined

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

    return headers
  }

  // Отправляет refresh cookie и отличает истёкшую сессию от сбоя сервера.
  private static async runRefresh(): Promise<boolean> {
    const response = await fetch("/api/auth/refresh", {
      method: "POST",
      credentials: "same-origin",
      signal: createRequestSignal(slowRequestTimeout)
    })
    if (response.status === 401) return false
    if (!response.ok) {
      throw new ApiError(Api.getErrorMessage(response.status), response.status)
    }
    return true
  }

  // Закрывает интерфейс, когда продолжить работу с текущей сессией нельзя.
  private static requireTelegramLogin(): never {
    window.dispatchEvent(new Event("telegram-auth-required"))
    throw new TelegramAuthRequiredError()
  }

  // Начинает вход по подписанным данным Telegram и получает cookies сессии.
  static async loginWithTelegram() {
    const initData = getTelegramInitData()
    if (!initData) return Api.loginAsTestUser()
    try {
      await Api.fetchPost("/api/auth/telegram", { init_data: initData }, {}, false, false)
      Api.sessionVersion += 1
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) Api.requireTelegramLogin()
      throw error
    }
  }

  // Временный вход без Telegram, сервер отвечает 404, пока он выключен.
  private static async loginAsTestUser() {
    try {
      await Api.fetchPost("/api/auth/test-login", {}, {}, false, false)
      Api.sessionVersion += 1
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) Api.requireTelegramLogin()
      throw error
    }
  }

  // При отказе refresh повторяет Telegram-вход тем же способом, что при запуске.
  private static async recoverSession() {
    if (await Api.runRefresh()) Api.sessionVersion += 1
    else await Api.loginWithTelegram()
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
        signal: createRequestSignal(timeout, init.signal)
      })
    }
    // Повторяет только GET, сохраняя прежнее поведение остальных методов.
    async function doFetch() {
      return method === "GET" ? retryGet(fetchResponse, init.signal) : fetchResponse()
    }
    // Преобразует HTTP или сетевую ошибку в пользовательскую ApiError.
    function fail(status: number | "network"): never {
      if (notifyUnavailable && isUnavailable(status) && !path.startsWith("/api/auth/")) {
        unavailableListeners.forEach((listener) => listener())
      }
      throw new ApiError(Api.getErrorMessage(status, errors, errorsReplace), status)
    }

    const sessionVersion = Api.sessionVersion
    let response: Response
    try {
      response = await doFetch()

      checkAborted(init.signal)
      if (withAuth && response.status === 401) {
        await Api.ensureSession(sessionVersion)
        checkAborted(init.signal)
        response = await doFetch()
        checkAborted(init.signal)
        if (response.status === 401) Api.requireTelegramLogin()
      }
    }
    catch (error) {
      checkAborted(init.signal)
      if (isTimeout(error)) fail(504)
      if (error instanceof TypeError) fail("network")
      if (error instanceof ApiError && isUnavailable(error.status ?? 500)) fail(error.status ?? 500)
      throw error
    }

    checkAborted(init.signal)
    if (!response.ok) fail(response.status)

    return response
  }

  // Запрашивает данные без тела.
  static async fetchGet(
    path: string,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true,
    signal?: AbortSignal,
    notifyUnavailable = true
  ): Promise<Response> {
    return Api.request(path, { method: "GET", signal }, errors, errorsReplace, withAuth, "json", notifyUnavailable)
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
