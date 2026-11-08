import { z } from "zod"

export const authUserSchema = z.object({
  id: z.number(),
  telegram_id: z.number(),
  username: z.string().nullable(),
  first_name: z.string(),
  last_name: z.string().nullable(),
  has_avatar: z.boolean().default(false),
  telegram_notifications_enabled: z.boolean().default(true),
  created_at: z.string()
})

export const telegramAuthResponseSchema = z.object({
  user: authUserSchema
})

export type AuthUser = z.infer<typeof authUserSchema>
