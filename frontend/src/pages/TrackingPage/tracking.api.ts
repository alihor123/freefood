import { z } from "zod"
import { Api } from "../../services/api"
import { parseApiResponse } from "../../services/response"

const productSchema = z.object({
  id: z.number(),
  name: z.string(),
  image_url: z.string().nullable().optional(),
  store_id: z.number()
})

const categorySchema = z.object({
  id: z.number(),
  name: z.string(),
  store_id: z.number().nullable().optional()
})

const storeSchema = z.object({
  id: z.number(),
  code: z.string(),
  name: z.string(),
  logo_url: z.string().nullable().optional(),
  is_active: z.boolean()
})

export const trackingRuleSchema = z.object({
  id: z.number(),
  store_id: z.number().nullable(),
  store: storeSchema.nullable(),
  product_id: z.number().nullable(),
  category_id: z.number().nullable(),
  min_discount_percent: z.coerce.number(),
  is_active: z.boolean(),
  product: productSchema.nullable().optional(),
  category: categorySchema.nullable().optional()
})

export type TrackingRule = z.infer<typeof trackingRuleSchema>

const trackingListSchema = z.object({
  items: z.array(trackingRuleSchema),
  pages: z.number().int().nonnegative()
})

// Загружает все страницы правил, если список превышает лимит API.
export async function loadTracking() {
  const items = new Map<number, TrackingRule>()
  let page = 1
  while (true) {
    const response = await Api.fetchGet(`/api/tracking?page=${page}&page_size=100`)
    const result = await parseApiResponse(response, trackingListSchema)
    result.items.forEach((rule) => items.set(rule.id, rule))
    if (page >= result.pages) return { items: Array.from(items.values()) }
    page += 1
  }
}

// Создаёт активное правило для товара или категории.
export async function createTracking(target: { type: "product" | "category", id: number }, threshold: number) {
  const response = await Api.fetchPost("/api/tracking", {
    [target.type === "product" ? "product_id" : "category_id"]: target.id,
    min_discount_percent: threshold,
    is_active: true
  }, { 409: "Такое отслеживание уже есть в вашем списке" })
  return parseApiResponse(response, trackingRuleSchema)
}

// Обновляет параметры правила отслеживания.
export async function updateTracking(id: number, values: { min_discount_percent?: number, is_active?: boolean }) {
  const response = await Api.fetchPatch(`/api/tracking/${id}`, values)
  return parseApiResponse(response, trackingRuleSchema)
}

// Удаляет правило отслеживания.
export async function deleteTracking(id: number) {
  await Api.fetchDelete(`/api/tracking/${id}`)
}
