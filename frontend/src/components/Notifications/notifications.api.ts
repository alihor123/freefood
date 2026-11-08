import { z } from "zod"
import { Api } from "../../services/api"
import { parseApiResponse, throwApiResponseError } from "../../services/response"

const notificationSchema = z.object({
  id: z.number(),
  product_id: z.number().nullable(),
  product_name: z.string(),
  store_name: z.string(),
  price_kopecks: z.number().nullable(),
  discount_percent: z.union([z.number(), z.string()]).transform(Number),
  created_at: z.string(),
  image_url: z.string().nullable().default(null),
  category_name: z.string().nullable().default(null),
  previous_price_kopecks: z.number().nullable().default(null),
  read_at: z.string().nullable().default(null),
  is_category: z.boolean().default(false)
})

const markNotificationReadSchema = z.object({ read_at: z.string() })

export type Notification = z.infer<typeof notificationSchema>

// Загружает историю отправленных уведомлений.
export async function getNotifications(signal: AbortSignal) {
  try {
    const response = await Api.fetchGet("/api/notifications", {}, false, true, signal)
    return await parseApiResponse(response, z.array(notificationSchema))
  } catch (error) {
    throwApiResponseError(error)
  }
}

// Сохраняет отметку о прочтении уведомления.
export async function markNotificationRead(id: number) {
  try {
    const response = await Api.fetchPatch(`/api/notifications/${id}/read`, {})
    return await parseApiResponse(response, markNotificationReadSchema)
  } catch (error) {
    throwApiResponseError(error)
  }
}
