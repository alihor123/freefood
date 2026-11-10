import { createContext, useCallback, useContext, useEffect, useRef, useState, type PropsWithChildren } from "react"
import { useToast } from "./ToastContext"
import { fetchCategories, fetchProducts, fetchStores, type CatalogFilters, type Category, type Product, type Store } from "../pages/CatalogPage/catalog.api"

type CatalogContextValue = {
  products: Product[]
  stores: Store[]
  categories: Category[]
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
  cancelCurrentRequest: () => void
}

export const defaultCatalogFilters: CatalogFilters = {
  search: "",
  storeIds: [],
  categoryId: null,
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
  const [products, setProducts] = useState<Product[]>([])
  const [stores, setStores] = useState<Store[]>([])
  const [categories, setCategories] = useState<Category[]>([])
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
  const generationRef = useRef(0)
  const requestRef = useRef<AbortController | null>(null)
  const appendInFlightRef = useRef(false)
  const filtersRef = useRef(defaultCatalogFilters)
  const { showToast } = useToast()

  // Отменяет активный запрос каталога.
  function cancelCurrentRequest() {
    requestRef.current?.abort()
  }

  // Перезапускает первую страницу и делит один активный запрос между вызовами.
  const loadFirstPage = useCallback(function loadFirstPage(nextFilters: CatalogFilters) {
    const generation = ++generationRef.current
    requestRef.current?.abort()
    const controller = new AbortController()
    requestRef.current = controller
    appendInFlightRef.current = false
    initializedRef.current = false
    setProducts([])
    setPage(0)
    setPages(0)
    setIsLoadingMore(false)
    setLoadMoreError(false)
    setIsLoading(true)
    setError(false)

    // Справочники заполняют фильтры независимо от карточек товаров.
    async function loadStores() {
      try {
        const result = await fetchStores(controller.signal)
        if (generation === generationRef.current && !controller.signal.aborted) setStores(result)
      } catch {
        // Список товаров доступен и без справочника.
      }
    }

    async function loadCategories() {
      try {
        const result = await fetchCategories([], controller.signal)
        if (generation === generationRef.current && !controller.signal.aborted) setCategories(result)
      } catch {
        // Ошибка справочника не скрывает уже загруженные карточки.
      }
    }

    // Первая страница завершается, как только получены товары.
    async function loadFirstPageData() {
      try {
        const result = await fetchProducts(nextFilters, 1, controller.signal)
        if (generation !== generationRef.current) return
        setProducts(result.items)
        setPage(result.page)
        setPages(result.pages)
        initializedRef.current = true
      }
      catch {
        if (controller.signal.aborted) return
        if (generation === generationRef.current) {
          setError(true)
          showToast({ message: "Не удалось загрузить товары", type: "error" })
        }
      }
      finally {
        if (generation === generationRef.current) {
          setIsLoading(false)
          initialRequestRef.current = null
        }
      }
    }

    const request = loadFirstPageData()
    if (!stores.length) void loadStores()
    if (!categories.length) void loadCategories()
    initialRequestRef.current = request
    return request
  }, [categories, showToast, stores])

  // Возврат к готовому каталогу не запрашивает первую страницу заново.
  const initialize = useCallback(async function initialize() {
    if (initializedRef.current) return
    return initialRequestRef.current ?? loadFirstPage(filtersRef.current)
  }, [loadFirstPage])

  // Отменяет старые страницы, когда каталог другого города заменяет этот.
  useEffect(function cancelOnUnmount() {
    return function cancelCatalog() {
      generationRef.current += 1
      requestRef.current?.abort()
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
    if (appendInFlightRef.current || isLoading || page === 0 || page >= pages) return
    appendInFlightRef.current = true
    const generation = generationRef.current
    const controller = new AbortController()
    requestRef.current = controller
    setIsLoadingMore(true)
    setLoadMoreError(false)
    try {
      const result = await fetchProducts(filters, page + 1, controller.signal)
      if (generation !== generationRef.current) return
      setProducts((current) => mergeProducts(current, result.items))
      setPage(result.page)
      setPages(result.pages)
    }
    catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") return
      if (generation === generationRef.current) {
        setLoadMoreError(true)
        showToast({ message: "Не удалось загрузить следующие товары", type: "error" })
      }
    }
    finally {
      if (generation === generationRef.current) {
        appendInFlightRef.current = false
        setIsLoadingMore(false)
      }
    }
  }

  return (
    <CatalogContext.Provider value={{
      products,
      stores,
      categories,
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
      cancelCurrentRequest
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
