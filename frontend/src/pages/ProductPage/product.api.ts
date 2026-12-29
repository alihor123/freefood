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
  loyalty_card: z.boolean().optional().default(false),
  price_unit: z.string().nullable().optional().default(null),
  quantity: nullableNumber.default(null),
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
  favorite_offers: z.array(productOfferSchema).optional(),
  selected_offers: z.array(productOfferSchema).nullable().default(null),
  checked_locations: z.number(),
  total_locations: z.number(),
  selected_checked_locations: z.number().nullable().default(null),
  selected_total_locations: z.number().nullable().default(null)
})

export type ProductDetail = z.infer<typeof productDetailSchema>
export type ProductOffer = z.infer<typeof productOfferSchema>

const productOfferRefreshSchema = z.object({
  product: productDetailSchema,
  after_location_id: z.number(),
  remaining_locations: z.number(),
  failed_locations: z.number()
})

// Загружает карточку товара и проверяет ответ API по схеме.
export async function fetchProduct(productId: string, locationIds?: number[]) {
  try {
    const query = new URLSearchParams()
    locationIds?.forEach((id) => query.append("location_ids", String(id)))
    const search = query.toString()
    const suffix = search ? "?" + search : ""
    const response = await Api.fetchGet("/api/products/" + productId + suffix, {}, false, true, false)
    return await parseApiResponse(response, productDetailSchema)
  }
  catch (error) {
    throwApiResponseError(error)
  }
}

// Обновляет предложения товара, начиная с указанного магазина.
export async function fetchProductOfferRefresh(
  productId: string,
  scope: "favorites" | "selected",
  locationIds: number[] | undefined,
  afterLocationId: number
) {
  try {
    const response = await Api.fetchPost(
      "/api/products/" + productId + "/offers/refresh",
      {
        scope,
        location_ids: locationIds,
        after_location_id: afterLocationId
      },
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
