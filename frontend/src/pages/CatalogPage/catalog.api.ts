import { z } from "zod"
import { Api } from "../../services/api"
import { parseApiResponse, throwApiResponseError } from "../../services/response"

// Преобразует числовые строки, сохраняя null и некорректные значения для проверки схемой.
function preprocessNullableNumber(value: unknown) {
  if (value === null || value === undefined) return value
  if (typeof value === "number") return value
  if (typeof value === "string" && value.trim() !== "") return Number(value)
  return value
}

export const nullableNumber = z.preprocess(preprocessNullableNumber, z.number().finite().nullable())

const priceStatusSchema = z.enum(["available", "check_price", "out_of_stock", "choose_stores"])

// Подписи цены одинаковы в списке и в карточке товара.
export function missingPriceLabel(status: z.infer<typeof priceStatusSchema> | undefined) {
  if (status === "choose_stores") return "Выберите магазины"
  if (status === "out_of_stock") return "Нет в наличии"
  return "Проверьте цену"
}

export const productSchema = z.object({
  id: z.number(),
  store_id: z.number(),
  category_id: z.number().nullable(),
  name: z.string(),
  image_url: z.string().nullable(),
  current_price: nullableNumber,
  price_status: priceStatusSchema.optional(),
  previous_price: nullableNumber,
  discount_percent: nullableNumber,
  in_stock: z.boolean().nullable(),
  loyalty_card: z.boolean().optional().default(false),
  price_unit: z.string().nullable().optional().default(null),
  last_checked: z.string().nullable().optional(),
  price_location_id: z.number().nullable().optional(),
  price_location_address: z.string().nullable()
})

const locationSchema = z.object({
  id: z.number(),
  address: z.string(),
  is_active: z.boolean().default(true),
  store_id: z.number()
})
const productsResponseSchema = z.object({
  items: z.array(productSchema),
  total: z.number(),
  page: z.number(),
  page_size: z.number(),
  pages: z.number()
})

const storeSchema = z.object({
  id: z.number(),
  code: z.string(),
  name: z.string(),
  logo_url: z.string().nullable().optional(),
  is_active: z.boolean().optional()
})

const storesResponseSchema = z.object({ items: z.array(storeSchema) })
const categorySchema = z.object({
  id: z.number(),
  store_id: z.number().nullable().optional(),
  code: z.string().optional(),
  name: z.string(),
  product_count: z.number().nullable().optional()
})
const categoriesResponseSchema = z.object({ items: z.array(categorySchema) })
const catalogFiltersSchema = z.object({
  stores: z.array(storeSchema),
  categories: z.array(categorySchema),
  locations: z.array(locationSchema).nullable()
})

export type Product = z.infer<typeof productSchema>
export type Store = z.infer<typeof storeSchema>
export type Category = z.infer<typeof categorySchema>
export type CatalogLocation = z.infer<typeof locationSchema>
export type CatalogFilters = {
  search: string
  storeIds: number[]
  locationIds: number[]
  categoryIds: number[]
  minDiscountPercent: number | null
  minPrice: number | null
  maxPrice: number | null
  inStock: boolean | null
  sort: "discount_desc" | "price_asc" | "price_desc" | "recently_checked"
}

// Собирает query параметры и повторяет ключи для массивов значений.
function queryString(values: Record<string, unknown>) {
  const query = new URLSearchParams()
  Object.entries(values).forEach(([key, value]) => {
    if (Array.isArray(value)) value.forEach((item) => query.append(key, String(item)))
    else if (value !== null && value !== undefined) query.set(key, String(value))
  })
  const search = query.toString()
  return search ? `?${search}` : ""
}

// Загружает страницу товаров с активными фильтрами каталога.
export async function fetchProducts(filters: CatalogFilters, page: number) {
  const params = queryString({
    search: filters.search.trim() || null,
    store_ids: filters.storeIds,
    location_ids: filters.locationIds,
    category_ids: filters.categoryIds,
    min_discount_percent: filters.minDiscountPercent,
    min_price: filters.minPrice,
    max_price: filters.maxPrice,
    in_stock: filters.inStock,
    sort: filters.sort,
    page,
    page_size: 20
  })
  try {
    const response = await Api.fetchGet(`/api/products${params}`, {}, false, true, false)
    return await parseApiResponse(response, productsResponseSchema)
  }
  catch (error) {
    throwApiResponseError(error)
  }
}

// Загружает список магазинов для фильтров каталога.
export async function fetchStores() {
  try {
    const response = await Api.fetchGet("/api/stores", {}, false, true, false)
    return (await parseApiResponse(response, storesResponseSchema)).items
  }
  catch (error) {
    throwApiResponseError(error)
  }
}

// Загружает категории выбранных магазинов.
export async function fetchCategories(storeIds: number[]) {
  const params = queryString({ store_ids: storeIds })
  try {
    const response = await Api.fetchGet(`/api/categories${params}`, {}, false, true, false)
    return (await parseApiResponse(response, categoriesResponseSchema)).items
  }
  catch (error) {
    throwApiResponseError(error)
  }
}

// Загружает справочники каталога и адреса активного города одним запросом.
export async function fetchCatalogFilters() {
  try {
    const response = await Api.fetchGet("/api/catalog/filters", {}, false, true, false)
    const result = await parseApiResponse(response, catalogFiltersSchema)
    return { ...result, locations: result.locations ?? [] }
  }
  catch (error) {
    throwApiResponseError(error)
  }
}
