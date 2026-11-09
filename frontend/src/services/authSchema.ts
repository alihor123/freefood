import { z } from "zod"

export const citySchema = z.object({ id: z.number(), name: z.string(), region: z.string() })

export const authUserSchema = z.object({
  id: z.number(),
  telegram_id: z.number(),
  username: z.string().nullable(),
  first_name: z.string(),
  last_name: z.string().nullable(),
  has_avatar: z.boolean().default(false),
  telegram_notifications_enabled: z.boolean().default(true),
  city: citySchema.optional(),
  created_at: z.string()
})

export type AuthUser = z.infer<typeof authUserSchema>
