import { createContext, useCallback, useContext, useEffect, useRef, useState, type PropsWithChildren } from "react"
import { useToast } from "./ToastContext"
import { useCity } from "./CityContext"
import { fetchCatalogFilters, fetchProducts, type CatalogFilters, type CatalogLocation, type Category, type Product, type Store } from "../pages/CatalogPage/catalog.api"

type CatalogContextValue = {
  products: Product[]
  stores: Store[]
  locations: CatalogLocation[]
  categories: Category[]
  filtersLoading: boolean
  filtersError: boolean
  filters: CatalogFilters
  page: number
  pages: number
  isLoading: boolean
  isLoadingMore: boolean
  loadMoreError: boolean
  error: boolean
  scrollPositionRef: { current: number }
  initialize: () => Promise<void>
  loadNextPage: () => Promise<void>
  applyFilters: (filters: CatalogFilters) => Promise<void>
  setSearch: (search: string) => Promise<void>
  retryFilters: () => Promise<void>
}

export const defaultCatalogFilters: CatalogFilters = {
  search: "",
  storeIds: [],
  locationIds: [],
  categoryIds: [],
  minDiscountPercent: null,
  minPrice: null,
  maxPrice: null,
  inStock: null,
  sort: "discount_desc"
}

const CatalogContext = createContext<CatalogContextValue | null>(null)

// Объединяет страницы, оставляя одну запись на товар.
function mergeProducts(current: Product[], incoming: Product[]) {
  const byId = new Map(current.map((product) => [product.id, product]))
  incoming.forEach((product) => byId.set(product.id, product))
  return Array.from(byId.values())
}

// Хранит каталог, применённые фильтры и позицию списка между экранами.
export function CatalogProvider({ children }: PropsWithChildren) {
  const { favoritesVersion } = useCity()
  const [products, setProducts] = useState<Product[]>([])
  const [stores, setStores] = useState<Store[]>([])
  const [locations, setLocations] = useState<CatalogLocation[]>([])
  const [categories, setCategories] = useState<Category[]>([])
  const [filtersLoading, setFiltersLoading] = useState(true)
  const [filtersError, setFiltersError] = useState(false)
  const [filters, setFilters] = useState(defaultCatalogFilters)
  const [page, setPage] = useState(0)
  const [pages, setPages] = useState(0)
  const [isLoading, setIsLoading] = useState(true)
  const [isLoadingMore, setIsLoadingMore] = useState(false)
  const [loadMoreError, setLoadMoreError] = useState(false)
  const [error, setError] = useState(false)
  const scrollPositionRef = useRef(0)
  const initializedRef = useRef(false)
  const initialRequestRef = useRef<Promise<void> | null>(null)
  const filtersRequestRef = useRef<Promise<void> | null>(null)
  const filtersLoadedRef = useRef(false)
  const filtersAttemptedRef = useRef(false)
  // Ответы старого поиска и его страниц проверяются по номеру запроса.
  const requestIdRef = useRef(0)
  const appendInFlightRef = useRef(false)
  const filtersRef = useRef(defaultCatalogFilters)
  // Отмечает версию избранных, которую каталог уже учёл.
  const lastFavoritesVersion = useRef(favoritesVersion)
  const { showToast } = useToast()

  // Загружает общие справочники один раз за время жизни каталога.
  const loadCatalogFilters = useCallback(async function loadCatalogFilters(force = false) {
    if (filtersLoadedRef.current) return
    if (filtersAttemptedRef.current && !force) return
    if (filtersRequestRef.current) return filtersRequestRef.current
    filtersAttemptedRef.current = true
    setFiltersLoading(true)
    setFiltersError(false)

    const request = (async function requestCatalogFilters() {
      try {
        const result = await fetchCatalogFilters()
        setStores(result.stores)
        setCategories(result.categories)
        setLocations(result.locations)
        filtersLoadedRef.current = true
      } catch {
        setFiltersError(true)
      } finally {
        setFiltersLoading(false)
        filtersRequestRef.current = null
      }
    })()
    filtersRequestRef.current = request
    return request
  }, [])

  // Перезапускает первую страницу и делит один активный запрос между вызовами.
  const loadFirstPage = useCallback(function loadFirstPage(nextFilters: CatalogFilters) {
    const requestId = ++requestIdRef.current
    appendInFlightRef.current = false
    initializedRef.current = false
    setProducts([])
    setPage(0)
    setPages(0)
    setIsLoadingMore(false)
    setLoadMoreError(false)
    setIsLoading(true)
    setError(false)

    // Первая страница завершается, как только получены товары.
    async function loadFirstPageData() {
      try {
        const result = await fetchProducts(nextFilters, 1)
        if (requestId !== requestIdRef.current) return
        setProducts(result.items)
        setPage(result.page)
        setPages(result.pages)
        initializedRef.current = true
      }
      catch {
        if (requestId === requestIdRef.current) {
          setError(true)
          showToast({ message: "Не удалось загрузить товары", type: "error" })
        }
      }
      finally {
        if (requestId === requestIdRef.current) {
          setIsLoading(false)
          initialRequestRef.current = null
        }
      }
    }

    const request = loadFirstPageData()
    initialRequestRef.current = request
    return request
  }, [showToast])

  // После сохранения избранного обновляем цены с текущим поиском и фильтрами.
  useEffect(function reloadAfterFavoritesChange() {
    if (lastFavoritesVersion.current === favoritesVersion) return
    lastFavoritesVersion.current = favoritesVersion
    if (initializedRef.current || initialRequestRef.current) {
      void loadFirstPage(filtersRef.current)
    }
  }, [favoritesVersion, loadFirstPage])

  // Возврат к готовому каталогу не запрашивает первую страницу заново.
  const initialize = useCallback(async function initialize() {
    void loadCatalogFilters()
    if (initializedRef.current) return
    return initialRequestRef.current ?? loadFirstPage(filtersRef.current)
  }, [loadCatalogFilters, loadFirstPage])

  // Игнорирует незавершённые ответы после смены города.
  useEffect(function invalidateOnUnmount() {
    return function invalidateCatalog() {
      requestIdRef.current += 1
      initialRequestRef.current = null
    }
  }, [])

  // Сохраняет фильтры и загружает соответствующий каталог.
  async function applyFilters(nextFilters: CatalogFilters) {
    filtersRef.current = nextFilters
    scrollPositionRef.current = 0
    setFilters(nextFilters)
    await loadFirstPage(nextFilters)
  }

  // Меняет поисковую строку, сохраняя остальные фильтры.
  const setSearch = useCallback(async function setSearch(search: string) {
    const nextFilters = { ...filtersRef.current, search }
    filtersRef.current = nextFilters
    scrollPositionRef.current = 0
    setFilters(nextFilters)
    await loadFirstPage(nextFilters)
  }, [loadFirstPage])

  // Добавляет следующую страницу, если загрузка ещё не выполняется.
  async function loadNextPage() {
    if (appendInFlightRef.current || !initializedRef.current || filters !== filtersRef.current || page >= pages) return
    appendInFlightRef.current = true
    const requestId = requestIdRef.current
    setIsLoadingMore(true)
    setLoadMoreError(false)
    try {
      const result = await fetchProducts(filters, page + 1)
      if (requestId !== requestIdRef.current) return
      setProducts((current) => mergeProducts(current, result.items))
      setPage(result.page)
      setPages(result.pages)
    }
    catch {
      if (requestId === requestIdRef.current) {
        setLoadMoreError(true)
        showToast({ message: "Не удалось загрузить следующие товары", type: "error" })
      }
    }
    finally {
      if (requestId === requestIdRef.current) {
        appendInFlightRef.current = false
        setIsLoadingMore(false)
      }
    }
  }

  return (
    <CatalogContext.Provider value={{
      products,
      stores,
      locations,
      categories,
      filtersLoading,
      filtersError,
      filters,
      page,
      pages,
      isLoading,
      isLoadingMore,
      loadMoreError,
      error,
      scrollPositionRef,
      initialize,
      loadNextPage,
      applyFilters,
      setSearch,
      retryFilters: () => loadCatalogFilters(true)
    }}>
      {children}
    </CatalogContext.Provider>
  )
}

// Возвращает состояние каталога внутри провайдера.
export function useCatalog() {
  const context = useContext(CatalogContext)
  if (!context) throw new Error("useCatalog должен использоваться внутри CatalogProvider")
  return context
}
