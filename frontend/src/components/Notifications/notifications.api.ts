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
  created_at: z.string()
})

export type Notification = z.infer<typeof notificationSchema>

// Загружает историю отправленных уведомлений после открытия шторки.
export async function getNotifications(signal: AbortSignal) {
  try {
    const response = await Api.fetchGet("/api/notifications", {}, false, true, signal)
    return await parseApiResponse(response, z.array(notificationSchema))
  } catch (error) {
    throwApiResponseError(error)
  }
}
