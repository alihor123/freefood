import { z } from "zod"
import { Api } from "../../services/api"
import { parseApiResponse, throwApiResponseError } from "../../services/response"

const notificationSchema = z.object({
  id: z.number(),
  product_id: z.number().nullable(),
  product_name: z.string(),
  store_name: z.string(),
  price_kopecks: z.number().nullable(),
  loyalty_card: z.boolean().optional().default(false),
  price_unit: z.string().nullable().optional().default(null),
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
export const NOTIFICATIONS_PAGE_SIZE = 30

// Загружает историю отправленных уведомлений.
export async function getNotifications(beforeId?: number) {
  try {
    const query = new URLSearchParams({ limit: String(NOTIFICATIONS_PAGE_SIZE) })
    if (beforeId !== undefined) query.set("before_id", String(beforeId))
    const response = await Api.fetchGet(`/api/notifications?${query}`, {}, false, true, false)
    const hasOlderUnread = response.headers.get("X-Has-Older-Unread") === "1"
    const items = await parseApiResponse(response, z.array(notificationSchema))
    return { items, hasOlderUnread }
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

// Сохраняет отметку о прочтении всей истории.
export async function markAllNotificationsRead() {
  try {
    const response = await Api.fetchPatch("/api/notifications/read-all", {})
    return await parseApiResponse(response, markNotificationReadSchema)
  } catch (error) {
    throwApiResponseError(error)
  }
}
