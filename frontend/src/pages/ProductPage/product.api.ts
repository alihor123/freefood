import { z } from "zod"
import { Api } from "../../services/api"
import { parseApiResponse, throwApiResponseError } from "../../services/response"
import { nullableNumber, productSchema } from "../CatalogPage/catalog.api"

const productOfferSchema = z.object({
  location_id: z.number(),
  address: z.string(),
  current_price: nullableNumber,
  previous_price: nullableNumber,
  discount_percent: nullableNumber,
  in_stock: z.boolean().nullable(),
  last_checked: z.string().nullable()
})

const productDetailSchema = productSchema.extend({
  last_checked: z.string().nullable(),
  price_location_id: z.number().nullable(),
  description: z.string().nullable(),
  catalog_location_id: z.number().nullable(),
  catalog_location_address: z.string().nullable(),
  catalog_offer: productOfferSchema.nullable().default(null),
  offers: z.array(productOfferSchema),
  checked_locations: z.number(),
  total_locations: z.number()
})

export type ProductDetail = z.infer<typeof productDetailSchema>

const productOfferRefreshSchema = z.object({
  product: productDetailSchema,
  after_location_id: z.number(),
  remaining_locations: z.number(),
  failed_locations: z.number()
})

// Загружает карточку товара и проверяет ответ API по схеме.
export async function fetchProduct(productId: string) {
  try {
    const response = await Api.fetchGet(`/api/products/${productId}`, {}, false, true, false)
    return await parseApiResponse(response, productDetailSchema)
  }
  catch (error) {
    throwApiResponseError(error)
  }
}

// Обновляет предложения товара, начиная с указанного магазина.
export async function fetchProductOfferRefresh(productId: string, afterLocationId: number) {
  try {
    const response = await Api.fetchPost(
      `/api/products/${productId}/offers/refresh`,
      { after_location_id: afterLocationId },
      {},
      false,
      true
    )
    return await parseApiResponse(response, productOfferRefreshSchema)
  }
  catch (error) {
    throwApiResponseError(error)
  }
}
