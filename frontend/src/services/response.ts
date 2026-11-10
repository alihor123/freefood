import { ApiError } from "./api"
import { ZodError, type ZodType } from "zod"

// Читает JSON и проверяет его по схеме ответа.
export async function parseApiResponse<T>(response: Response, schema: ZodType<T>): Promise<T> {
  let data: unknown
  try {
    data = await response.json()
  } catch (error) {
    // После заголовков загрузка тела тоже может оборваться или превысить таймаут.
    if (error instanceof TypeError || (error instanceof DOMException && error.name === "TimeoutError")) {
      throw new ApiError("Не удалось загрузить ответ сервера. Проверьте соединение", "network")
    }
    throw error
  }
  return schema.parse(data)
}

// Скрывает технические детали ошибки схемы от пользователя.
export function throwApiResponseError(error: unknown): never {
  if (error instanceof ZodError) {
    throw new ApiError("Ошибка, попробуйте позже")
  }

  throw error
}
