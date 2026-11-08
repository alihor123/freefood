import { z } from "zod"
import { Api } from "../../services/api"
import { parseApiResponse, throwApiResponseError } from "../../services/response"
import { nullableNumber, productSchema } from "../CatalogPage/catalog.api"

const productDetailSchema = productSchema.extend({
  last_checked: z.string().nullable(),
  price_location_id: z.number().nullable(),
  description: z.string().nullable(),
  catalog_location_id: z.number().nullable(),
  catalog_location_address: z.string().nullable(),
  offers: z.array(z.object({
    location_id: z.number(),
    address: z.string(),
    current_price: nullableNumber,
    discount_percent: nullableNumber,
    in_stock: z.boolean().nullable(),
    last_checked: z.string().nullable()
  })),
  checked_locations: z.number(),
  total_locations: z.number()
})

export type ProductDetail = z.infer<typeof productDetailSchema>

// Загружает карточку товара и проверяет ответ API по схеме.
export async function fetchProduct(productId: string, signal: AbortSignal) {
  try {
    const response = await Api.fetchGet(`/api/products/${productId}`, {}, false, false, signal)
    return await parseApiResponse(response, productDetailSchema)
  }
  catch (error) {
    throwApiResponseError(error)
  }
}
