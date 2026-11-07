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

  constructor(message: string, status?: number | "network") {
    super(message)
    this.name = "ApiError"
    this.status = status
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

const requestTimeout = 15000
const slowRequestTimeout = 30000
const getRetryDelays = [500, 1000]

// Отличает истечение таймаута запроса от остальных ошибок браузера.
function isTimeout(error: unknown) {
  return error instanceof DOMException && error.name === "TimeoutError"
}

// Временный сбой чтения допускает два повтора с растущей паузой.
async function retryGet(fetchResponse: () => Promise<Response>): Promise<Response> {
  for (const delay of getRetryDelays) {
    try {
      const response = await fetchResponse()
      if (![502, 503, 504].includes(response.status)) return response
    } catch (error) {
      if (!(error instanceof TypeError) && !isTimeout(error)) throw error
    }

    await new Promise<void>((resolve) => window.setTimeout(resolve, delay))
  }

  return fetchResponse()
}

export class Api {
  private static refreshPromise: Promise<boolean> | null = null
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
      signal: AbortSignal.timeout(slowRequestTimeout)
    })
    if (response.status === 401) return false
    if (!response.ok) {
      throw new ApiError(Api.getErrorMessage(response.status), response.status)
    }
    return true
  }

  // Параллельные запросы с 401 ждут одно обновление сессии.
  private static fetchRefresh(): Promise<boolean> {
    if (!Api.refreshPromise) {
      Api.refreshPromise = Api.runRefresh().finally(() => {
        Api.refreshPromise = null
      })
    }

    return Api.refreshPromise
  }

  // Отправляет запрос с cookies, таймаутом и одним повтором после обновления сессии.
  private static async request(
    path: string,
    init: RequestInit,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true,
    requestType: "json" | "file" = "json"
  ): Promise<Response> {
    const method = init.method ?? "GET"
    const timeout = method === "POST" || method === "PATCH"
      ? slowRequestTimeout
      : requestTimeout

    const fetchResponse = () => fetch(path, {
      ...init,
      credentials: "same-origin",
      headers: Api.getHeaders(requestType),
      signal: AbortSignal.timeout(timeout)
    })
    const doFetch = () => method === "GET" ? retryGet(fetchResponse) : fetchResponse()

    let response: Response
    try {
      response = await doFetch()

      if (withAuth && response.status === 401) {
        if (await Api.fetchRefresh()) {
          response = await doFetch()
        }
      }
    }
    catch (error) {
      if (isTimeout(error)) {
        throw new ApiError(Api.getErrorMessage(504, errors, errorsReplace), 504)
      }
      if (error instanceof TypeError) {
        throw new ApiError(Api.getErrorMessage("network", errors, errorsReplace), "network")
      }
      throw error
    }

    if (!response.ok) {
      throw new ApiError(Api.getErrorMessage(response.status, errors, errorsReplace), response.status)
    }

    return response
  }

  // Запрашивает данные без тела.
  static async fetchGet(
    path: string,
    errors: Errors = {},
    errorsReplace = false,
    withAuth = true
  ): Promise<Response> {
    return Api.request(path, { method: "GET" }, errors, errorsReplace, withAuth)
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
