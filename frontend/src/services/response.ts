import { ApiError } from "./api"
import { ZodError, type ZodType } from "zod"

// Читает JSON и проверяет его по схеме ответа.
export async function parseApiResponse<T>(response: Response, schema: ZodType<T>): Promise<T> {
  const data = await response.json()
  return schema.parse(data)
}

// Скрывает технические детали ошибки схемы от пользователя.
export function throwApiResponseError(error: unknown): never {
  if (error instanceof ZodError) {
    throw new ApiError("Ошибка, попробуйте позже")
  }

  throw error
}
