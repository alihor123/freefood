import { z } from "zod"

export const citySchema = z.object({ id: z.number(), name: z.string(), region: z.string() })

export const registrationSchema = z.object({
  needs_registration: z.literal(true),
  city: citySchema.nullable(),
  limit: z.number()
})

export const authUserSchema = z.object({
  id: z.number(),
  telegram_id: z.number(),
  username: z.string().nullable(),
  first_name: z.string(),
  last_name: z.string().nullable(),
  has_avatar: z.boolean().default(false),
  telegram_notifications_enabled: z.boolean().default(true),
  onboarding_completed: z.boolean(),
  favorite_locations_limit: z.number(),
  city: citySchema.optional(),
  created_at: z.string()
})

export type AuthUser = z.infer<typeof authUserSchema>
export type City = z.infer<typeof citySchema>
export type RegistrationInfo = z.infer<typeof registrationSchema>
