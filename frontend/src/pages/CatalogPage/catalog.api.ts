import { z } from "zod"
import { Api } from "../../services/api"
import { parseApiResponse, throwApiResponseError } from "../../services/response"

const nullableNumber = z.preprocess((value) => {
  if (value === null || value === undefined) return value
  if (typeof value === "number") return value
  if (typeof value === "string" && value.trim() !== "") return Number(value)
  return value
}, z.number().finite().nullable())

const productSchema = z.object({
  id: z.number(),
  store_id: z.number(),
  name: z.string(),
  image_url: z.string().nullable(),
  current_price: nullableNumber,
  previous_price: nullableNumber,
  discount_percent: nullableNumber,
  in_stock: z.boolean().nullable(),
  price_location_address: z.string().nullable()
})

const productsResponseSchema = z.object({
  items: z.array(productSchema)
})

const storeSchema = z.object({
  id: z.number(),
  name: z.string()
})

const storesResponseSchema = z.object({
  items: z.array(storeSchema)
})

export type Product = z.infer<typeof productSchema>
export type Store = z.infer<typeof storeSchema>

let catalogRequest: ReturnType<typeof fetchCatalog> | null = null

// Переиспользуем запрос, если загрузка каталога уже началась.
export function loadCatalog() {
  if (!catalogRequest) {
    catalogRequest = fetchCatalog().finally(() => {
      catalogRequest = null
    })
  }
  return catalogRequest
}

// Загружаем первую страницу каталога и справочник магазинов.
async function fetchCatalog() {
  try {
    const [productsResponse, storesResponse] = await Promise.all([
      Api.fetchGet("/api/products", {}, false, false),
      Api.fetchGet("/api/stores", {}, false, false)
    ])
    const [products, stores] = await Promise.all([
      parseApiResponse(productsResponse, productsResponseSchema),
      parseApiResponse(storesResponse, storesResponseSchema)
    ])

    return { products: products.items, stores: stores.items }
  }
  catch (error) {
    throwApiResponseError(error)
  }
}
