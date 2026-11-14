import { z } from "zod"

export const citySchema = z.object({ id: z.number(), name: z.string(), region: z.string() })

export const registrationSchema = z.object({
  needs_registration: z.literal(true),
  city: citySchema.nullable(),
  limit: z.number()
})

export const authUserSchema = z.object({
  id: z.number(),
  platform: z.enum(["telegram", "vk"]).default("telegram"),
  vk_group_id: z.number().nullish(),
  catalog_scan_all_locations: z.boolean().default(false),
  external_id: z.number().optional(),
  telegram_id: z.number().nullish(),
  username: z.string().nullable(),
  first_name: z.string(),
  last_name: z.string().nullable(),
  has_avatar: z.boolean().default(false),
  notifications_enabled: z.boolean().optional(),
  telegram_notifications_enabled: z.boolean().nullish(),
  onboarding_completed: z.boolean(),
  favorite_locations_limit: z.number(),
  city: citySchema.optional(),
  created_at: z.string()
}).transform((user) => ({
  ...user,
  external_id: user.external_id ?? user.telegram_id ?? user.id,
  notifications_enabled: user.notifications_enabled ?? user.telegram_notifications_enabled ?? true
}))

export type AuthUser = z.infer<typeof authUserSchema>
export type City = z.infer<typeof citySchema>
export type RegistrationInfo = z.infer<typeof registrationSchema>
