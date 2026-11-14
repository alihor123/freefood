import { useEffect, useLayoutEffect, useRef, useState } from "react"
import { AnimatePresence } from "framer-motion"
import { useLocation, useNavigate } from "react-router-dom"
import Logo from "../../assets/logo.svg?react"
import MagnitLogo from "../../assets/magnit.svg?react"
import CloseIcon from "../../assets/icons/close.svg?react"
import FilterIcon from "../../assets/icons/filter.svg?react"
import SearchIcon from "../../assets/icons/search.svg?react"
import BottomLoader from "../../components/Loading/BottomLoader"
import TopLoader from "../../components/Loading/TopLoader"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"
import { stripRouteSheet, useRouteSheet } from "../../hooks/useRouteSheet"
import FullScreenSheet from "../../components/FullScreenSheet/FullScreenSheet"
import DiscountSlider from "../../components/DiscountSlider/DiscountSlider"
import RadioIndicator from "../../components/RadioIndicator/RadioIndicator"
import PageHeader from "../../components/PageHeader/PageHeader"
import TrackingEditor, { type TrackingTarget } from "../TrackingPage/TrackingEditor"
import { useTrackingState } from "../../contexts/TrackingContext"
import { defaultCatalogFilters, useCatalog } from "../../contexts/CatalogContext"
import type { CatalogFilters, CatalogLocation } from "./catalog.api"
import { fetchLocations } from "./catalog.api"
import type { Product } from "./catalog.api"
import CategoryFilter from "./CategoryFilter"
import SearchCheckboxList from "../../components/SearchCheckboxList/SearchCheckboxList"
import { useAuth } from "../../contexts/AuthContext"
import styles from "./CatalogPage.module.css"
import { useCity } from "../../contexts/CityContext"

const priceFormatter = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 })

// Показывает каталог, поиск, фильтры и действия отслеживания товаров.
export default function CatalogPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const { trackedProductIds, productRules, isLoading: isTrackingLoading } = useTrackingState()
  const {
    products, stores, categories, filters, isLoading, isLoadingMore,
    loadMoreError, error, scrollPositionRef, pages, page, loadNextPage, applyFilters, setSearch, initialize
  } = useCatalog()
  const { city, status: cityStatus } = useCity()
  const { user } = useAuth()
  const catalogLoading = isLoading || cityStatus === "loading"
  const showLoading = useDelayedLoading(catalogLoading)
  const showMoreLoading = useDelayedLoading(isLoadingMore)
  const { open: isFilterOpen, setOpen: setFilterOpen } = useRouteSheet("filters")
  const [draftFilters, setDraftFilters] = useState<CatalogFilters>(defaultCatalogFilters)
  const [locations, setLocations] = useState<CatalogLocation[]>([])
  const [locationsLoading, setLocationsLoading] = useState(false)
  const [locationsError, setLocationsError] = useState(false)
  const showLocationsLoading = useDelayedLoading(locationsLoading)
  const wasFilterOpen = useRef(false)
  const [searchValue, setSearchValue] = useState(filters.search)
  const [trackingProduct, setTrackingProduct] = useState<Product | null>(null)
  const { open: isTrackingOpen, setOpen: setTrackingOpen } = useRouteSheet("tracking")
  const scrollRef = useRef<HTMLDivElement>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const canLoadAfterEndExitRef = useRef(true)

  // Инициализирует каталог при открытии страницы.
  useEffect(function initializeReadyCatalog() {
    if (cityStatus === "ready") void initialize()
  }, [cityStatus, initialize])

  // Восстанавливает сохранённую позицию прокрутки каталога.
  useLayoutEffect(function restoreCatalogScroll() {
    const root = scrollRef.current
    if (!root) return

    root.scrollTop = scrollPositionRef.current
  }, [scrollPositionRef])

  // После успешной страницы разрешаем догрузку, даже если маркер ещё в области видимости.
  useEffect(() => { canLoadAfterEndExitRef.current = true }, [page])

  // Следит за концом списка и загружает следующую страницу.
  useEffect(function observeEndOfCatalog() {
    const root = scrollRef.current
    const target = endRef.current
    if (!root || !target || isLoading || page >= pages) return

    // Разрешает повтор после выхода маркера из области видимости.
    function handleEntries(entries: IntersectionObserverEntry[]) {
      for (const entry of entries) {
        if (!entry.isIntersecting) {
          canLoadAfterEndExitRef.current = true
          continue
        }

        if (canLoadAfterEndExitRef.current && !isLoadingMore) {
          canLoadAfterEndExitRef.current = false
          void loadNextPage()
        }
      }
    }

    const observer = new IntersectionObserver(handleEntries, { root, rootMargin: "0px 0px 240px 0px" })
    observer.observe(target)
    return () => observer.disconnect()
  }, [isLoading, isLoadingMore, page, pages, loadNextPage])

  const trackingCategory = categories.find(({ id }) => id === trackingProduct?.category_id)
  const storeById = new Map(stores.map((store) => [store.id, store]))
  const storeNames = new Map(stores.map((store) => [store.id, store.name]))
  const trackingStore = trackingProduct ? storeById.get(trackingProduct.store_id) : undefined
  const trackingTargets: TrackingTarget[] = trackingProduct
    ? [{ type: "product", id: trackingProduct.id, name: trackingProduct.name, storeName: trackingStore?.name, storeCode: trackingStore?.code, storeLogoUrl: trackingStore?.logo_url, imageUrl: trackingProduct.image_url }]
    : []
  if (trackingCategory) {
    trackingTargets.push({ type: "category", id: trackingCategory.id, name: trackingCategory.name })
  }

  // Начинает черновик с применённых фильтров при любом способе открытия.
  useEffect(function initializeFilterDraftOnOpen() {
    if (isFilterOpen && !wasFilterOpen.current) setDraftFilters(filters)
    wasFilterOpen.current = isFilterOpen
  }, [filters, isFilterOpen])

  // Загружает адреса выбранных сетей только для пользователей с доступом.
  useEffect(function loadFilterLocations() {
    if (!user?.catalog_scan_all_locations) {
      setLocations([])
      setDraftFilters((current) => current.locationIds.length
        ? { ...current, locationIds: [] }
        : current)
      return
    }
    if (!isFilterOpen) return
    let cancelled = false
    setLocationsLoading(true)
    setLocationsError(false)
    setLocations([])

    async function load() {
      try {
        const result = await fetchLocations(draftFilters.storeIds)
        if (cancelled) return
        setLocations(result)
        const availableIds = new Set(result.map(({ id }) => id))
        setDraftFilters((current) => ({
          ...current,
          locationIds: current.locationIds.filter((id) => availableIds.has(id))
        }))
      } catch {
        if (!cancelled) {
          setLocationsError(true)
        }
      } finally {
        if (!cancelled) setLocationsLoading(false)
      }
    }

    void load()
    return function cancelLocationRequest() {
      cancelled = true
    }
  }, [draftFilters.storeIds, isFilterOpen, user?.catalog_scan_all_locations])

  // Закрывает прямую ссылку на редактор, если товар не выбран.
  useEffect(function closeUnknownTrackingSheet() {
    if (isTrackingOpen && !trackingProduct) setTrackingOpen(false)
  }, [isTrackingOpen, setTrackingOpen, trackingProduct])

  // Открывает выбранный товар, заменяя шаг редактора в истории.
  function openTrackedProduct(productId: number) {
    navigate(`/products/${productId}`, {
      replace: true,
      state: {
        backgroundLocation: stripRouteSheet(location, "tracking"),
        returnTo: location.pathname
      }
    })
  }

  // Сохраняет выбранный товар для редактора и добавляет его шаг в историю.
  function openTrackingForProduct(product: Product) {
    setTrackingProduct(product)
    setTrackingOpen(true)
  }

  // Применяет поисковый запрос из формы сразу.
  function submitSearch(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    resetCatalogScroll()
    void setSearch(searchValue.trim())
  }

  // Обновляет строку поиска до отправки запроса.
  function changeSearch(event: React.ChangeEvent<HTMLInputElement>) {
    setSearchValue(event.target.value)
  }

  // Открывает фильтры с последними применёнными значениями.
  function openFilters() {
    setDraftFilters(filters)
    setFilterOpen(true)
  }

  // Переключает магазин, сохраняя выбранные общие категории.
  function changeStore(storeId: number) {
    setDraftFilters((current) => {
      const storeIds = current.storeIds.includes(storeId)
        ? current.storeIds.filter((id) => id !== storeId)
        : [...current.storeIds, storeId]
      return {
        ...current,
        storeIds
      }
    })
  }

  // Сбрасывает прокрутку перед сменой состава каталога.
  function resetCatalogScroll() {
    if (scrollRef.current) scrollRef.current.scrollTop = 0
    scrollPositionRef.current = 0
    canLoadAfterEndExitRef.current = true
  }

  // Применяет черновик фильтров и закрывает панель.
  function applyDraftFilters() {
    resetCatalogScroll()
    void applyFilters({ ...draftFilters, search: searchValue.trim() })
    setFilterOpen(false)
  }

  // Сбрасывает фильтры и поиск к значениям по умолчанию.
  function resetFilters() {
    setDraftFilters(defaultCatalogFilters)
    setSearchValue("")
    resetCatalogScroll()
    void applyFilters(defaultCatalogFilters)
    setFilterOpen(false)
  }

  // Очищает поисковый запрос и обновляет каталог.
  function clearSearch() {
    setSearchValue("")
    resetCatalogScroll()
    void setSearch("")
  }

  // Применяет поиск после паузы во вводе.
  useEffect(function scheduleCatalogSearch() {
    // Запускает поиск после 200 мс без ввода.
    function runSearchDebounce() {
      const search = searchValue.trim()
      if (search === filters.search) return
      resetCatalogScroll()
      void setSearch(search)
    }

    const timer = window.setTimeout(runSearchDebounce, 200)
    return () => window.clearTimeout(timer)
  }, [filters.search, searchValue, scrollPositionRef, setSearch])

  return (
    <div className={styles.page}>
      <div className={styles.heading}>
        <PageHeader title="Продукты Даром" brand leading={<Logo className={styles.logo} aria-hidden="true" />} />
        <div className={styles.cityRow}>
          <span>{city?.name ?? "Город"}</span>
          <button className={styles.cityButton} type="button" onClick={() => navigate("/profile")}>
            Изменить
          </button>
        </div>
        <div className={styles.searchRow}>
          <form className={styles.search} onSubmit={submitSearch} role="search">
            <button type="submit" className={styles.clearSearch} aria-label="Найти" disabled={cityStatus !== "ready"}>
              <SearchIcon className={styles.searchIcon} aria-hidden="true" />
            </button>
            <input value={searchValue} onChange={changeSearch} placeholder="Поиск товаров" aria-label="Поиск товаров" enterKeyHint="search" maxLength={200} disabled={cityStatus !== "ready"} />
            {searchValue && <button type="button" className={styles.clearSearch} onClick={clearSearch} aria-label="Очистить поиск">
              <CloseIcon className={styles.searchIcon} aria-hidden="true" />
            </button>}
          </form>
          <button className={styles.filterButton} type="button" onClick={openFilters} aria-label="Открыть фильтры" disabled={cityStatus !== "ready"}>
            <FilterIcon aria-hidden="true" />
          </button>
        </div>
        <div className={styles.topLoaderArea}>
          <AnimatePresence>{showLoading && <TopLoader />}</AnimatePresence>
        </div>
      </div>

      <div
        className={styles.catalogBody}
        ref={scrollRef}
        onScroll={(event) => { scrollPositionRef.current = event.currentTarget.scrollTop }}
        role="region"
        aria-label="Каталог"
      >
        {showLoading && <div className={styles.grid} aria-label="Загружаем товары" aria-busy="true">
          {Array.from({ length: 8 }, (_, index) => <div className={styles.card} key={index} aria-hidden="true">
            <div className={`${styles.imageFrame} ${styles.skeletonImage}`} />
            <div className={styles.details}>
              <div className={`${styles.skeletonLine} ${styles.skeletonName}`} />
              <div className={`${styles.skeletonLine} ${styles.skeletonPrice}`} />
              <div className={`${styles.skeletonLine} ${styles.skeletonStore}`} />
            </div>
          </div>)}
        </div>}
        {(cityStatus === "failed" || (!catalogLoading && error)) && (
          <div className={styles.state}>
            <div className={styles.message}>Каталог недоступен</div>
          </div>
        )}
        {cityStatus === "ready" && !isLoading && !error && products.length === 0 && (
          <div className={styles.state}>
            <div className={styles.message}>Товары не найдены</div>
          </div>
        )}
        {cityStatus === "ready" && !isLoading && !error && products.length > 0 && <>
          <div className={styles.grid}>
            {products.map((product) => {
              const price = product.current_price
              const previousPrice = product.previous_price
              const discount = product.discount_percent
              const hasDiscount = discount !== null && discount > 0
              const storeName = storeNames.get(product.store_id) ?? "Магазин"
              return (
                <div className={styles.card} key={product.id}>
                  <button
                    className={styles.productButton}
                    type="button"
                    onClick={() => navigate(`/products/${product.id}`, {
                      state: {
                        returnTo: location.pathname,
                        backgroundLocation: location,
                        preview: {
                          product,
                          storeName: storeNames.get(product.store_id),
                          storeCode: storeById.get(product.store_id)?.code,
                          storeLogoUrl: storeById.get(product.store_id)?.logo_url,
                          categoryName: categories.find(({ id }) => id === product.category_id)?.name
                        }
                      }
                    })}
                    aria-label={`Открыть товар ${product.name}`}
                  >
                    <div className={styles.imageFrame}>
                      {product.image_url && (
                        <img
                          className={styles.productImage}
                          src={product.image_url}
                          alt=""
                          loading="lazy"
                          onError={(event) => { event.currentTarget.hidden = true }}
                        />
                      )}
                    </div>
                  <div className={styles.details}>
                    <div className={styles.name}>{product.name}</div>
                    <div className={styles.prices}>
                      <span className={hasDiscount ? `${styles.currentPrice} ${styles.salePrice}` : styles.currentPrice}>
                        {price === null ? "Цена не указана" : `${priceFormatter.format(price)} ₽`}
                      </span>
                      {hasDiscount && previousPrice !== null && price !== null && previousPrice > price && (
                        <span className={styles.oldPrice}>{priceFormatter.format(previousPrice)} ₽</span>
                      )}
                      {hasDiscount && (
                        <span className={styles.discount}>−{priceFormatter.format(discount)}%</span>
                      )}
                    </div>
                    <div className={styles.store}>
                      {storeName.toLocaleLowerCase("ru").includes("магнит") && (
                        <MagnitLogo className={styles.catalogStoreLogo} aria-hidden="true" />
                      )}
                      <span>{storeName}</span>
                    </div>
                    {product.in_stock === false && <div className={styles.availability}>Нет в наличии</div>}
                  </div>
                  </button>
                  <button
                    className={`${styles.trackButton} ${trackedProductIds.has(product.id) ? styles.trackedButton : ""}`}
                    type="button"
                    disabled={isTrackingLoading}
                    onClick={() => openTrackingForProduct(product)}
                  >
                    {trackedProductIds.has(product.id) ? "Отслеживается" : "Отслеживать"}
                  </button>
                </div>
              )
            })}
          </div>
          <div ref={endRef} className={styles.endMarker} aria-hidden="true" />
          {showMoreLoading && <BottomLoader />}
          {loadMoreError && <div className={styles.loadError}>Не удалось загрузить следующие товары. Прокрутите каталог вверх и вернитесь вниз, чтобы повторить.</div>}
        </>}
      </div>

      <FullScreenSheet open={isFilterOpen} onOpenChange={setFilterOpen} title="Фильтры" footer={
        <div className={styles.filterActions}>
          <button type="button" className={styles.resetButton} onClick={resetFilters}>
            Сбросить
          </button>
          <button type="button" className={styles.applyButton} onClick={applyDraftFilters} disabled={locationsLoading || locationsError}>
            Показать товары
          </button>
        </div>
      }>
        <div className={styles.filters}>
          <fieldset className={styles.filterGroup}>
            <legend>Магазины</legend>
            {stores.map((store) => (
              <label className={`${styles.checkbox} ${styles.storeChoice}`} key={store.id}>
                <input
                  type="checkbox"
                  checked={draftFilters.storeIds.includes(store.id)}
                  onChange={() => changeStore(store.id)}
                />
                {store.name.toLocaleLowerCase("ru").includes("магнит") && (
                  <MagnitLogo className={styles.storeLogo} aria-hidden="true" />
                )}
                {store.name}
              </label>
            ))}
          </fieldset>
          <fieldset className={styles.filterGroup}>
            <legend>Категории</legend>
            <CategoryFilter categories={categories} selectedIds={draftFilters.categoryIds}
              onSelectionChange={(categoryIds) => setDraftFilters((current) => ({ ...current, categoryIds }))} />
          </fieldset>
          {user?.catalog_scan_all_locations && (
            <fieldset className={styles.filterGroup}>
              <legend>Адреса</legend>
              {locationsError && <div className={styles.locationStatus}>Не удалось загрузить адреса</div>}
              {locationsLoading && showLocationsLoading && (
                <div className={styles.locationSkeletons} aria-label="Загружаем адреса" aria-busy="true">
                  {Array.from({ length: 3 }, (_, index) => (
                    <div className={styles.locationSkeleton} key={index}>
                      <span className={styles.locationSkeletonCheckbox} />
                      <span className={styles.locationSkeletonLabel} />
                    </div>
                  ))}
                </div>
              )}
              <SearchCheckboxList
                options={locations.map(({ id, address }) => ({ id, label: address }))}
                selectedIds={draftFilters.locationIds}
                onSelectionChange={(locationIds) => setDraftFilters((current) => ({ ...current, locationIds }))}
                searchLabel="Поиск по адресам"
                searchPlaceholder="Поиск по адресам"
                listLabel="Адреса магазинов"
                emptyMessage="Адреса не найдены"
                showEmptyMessage={!locationsLoading && !locationsError}
              />
            </fieldset>
          )}
          <div className={styles.filterGroup}>
            <DiscountSlider
              value={draftFilters.minDiscountPercent ?? 0}
              onChange={(value) => setDraftFilters((current) => ({
                ...current,
                minDiscountPercent: value || null
              }))}
              min={0}
              label="Скидка от"
            />
          </div>
          <fieldset className={styles.filterGroup}>
            <legend>Сортировка</legend>
            {([ ["discount_desc", "Сначала с большей скидкой"], ["price_asc", "Сначала дешевле"], ["price_desc", "Сначала дороже"], ["recently_checked", "Недавно проверенные"] ] as const).map(([value, label]) => (
              <label className={styles.sortOption} key={value}>
                <input
                  type="radio"
                  name="catalog-sort"
                  checked={draftFilters.sort === value}
                  onChange={() => setDraftFilters((current) => ({ ...current, sort: value }))}
                />
                <RadioIndicator checked={draftFilters.sort === value} />
                {label}
              </label>
            ))}
          </fieldset>
        </div>
      </FullScreenSheet>
      <TrackingEditor
        open={isTrackingOpen}
        onOpenChange={(open) => {
          setTrackingOpen(open)
          if (!open) setTrackingProduct(null)
        }}
        targets={trackingTargets}
        rule={trackingProduct ? productRules.get(trackingProduct.id) : undefined}
        reactivateOnSave
        onOpenProduct={openTrackedProduct}
      />
    </div>
  )
}
