import { useEffect, useLayoutEffect, useRef, useState } from "react"
import { AnimatePresence } from "framer-motion"
import { useLocation, useNavigate } from "react-router-dom"
import LocationIcon from "../../assets/icons/location.svg?react"
import Logo from "../../assets/logo.svg?react"
import { storeAddress } from "../../services/storeAddress"
import StoreLogo from "../../components/StoreLogo/StoreLogo"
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
import { missingPriceLabel, type CatalogFilters, type Product } from "./catalog.api"
import CategoryFilter from "./CategoryFilter"
import SearchCheckboxList from "../../components/SearchCheckboxList/SearchCheckboxList"
import styles from "./CatalogPage.module.css"
import { useCity } from "../../contexts/CityContext"

const priceFormatter = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 })

// Показывает каталог, поиск, фильтры и действия отслеживания товаров.
export default function CatalogPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const { trackedProductIds, productRules, isLoading: isTrackingLoading } = useTrackingState()
  const {
    products, stores, locations, categories, filters, isLoading, isLoadingMore,
    loadMoreError, error, scrollPositionRef, pages, page, loadNextPage, applyFilters, setSearch, initialize,
    filtersLoading, filtersError, retryFilters
  } = useCatalog()
  const { city, status: cityStatus, catalogScanAllLocations } = useCity()
  const catalogLoading = isLoading || cityStatus === "loading"
  const showLoading = useDelayedLoading(catalogLoading)
  const showMoreLoading = useDelayedLoading(isLoadingMore)
  const showFiltersLoading = useDelayedLoading(filtersLoading)
  const { open: isFilterOpen, setOpen: setFilterOpen } = useRouteSheet("filters")
  const [draftFilters, setDraftFilters] = useState<CatalogFilters>(defaultCatalogFilters)
  const wasFilterOpen = useRef(false)
  const [searchValue, setSearchValue] = useState(filters.search)
  const [trackingProduct, setTrackingProduct] = useState<Product | null>(null)
  const { open: isTrackingOpen, setOpen: setTrackingOpen } = useRouteSheet("tracking")
  // Панель движется внутри списка без перерисовки карточек на каждом пикселе.
  const toolbarRef = useRef<HTMLDivElement>(null)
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
    if (toolbarRef.current) toolbarRef.current.style.setProperty("--offset", -root.scrollTop + "px")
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

  // Закрывает прямую ссылку на редактор, если товар не выбран.
  useEffect(function closeUnknownTrackingSheet() {
    if (isTrackingOpen && !trackingProduct) setTrackingOpen(false)
  }, [isTrackingOpen, setTrackingOpen, trackingProduct])

  // Передаёт карточке те же адреса, по которым рассчитана цена в каталоге.
  function openProduct(product: Product, replace = false) {
    const locationIds = filters.locationIds.filter((id) =>
      locations.some((item) => item.id === id && item.store_id === product.store_id)
    )
    const store = storeById.get(product.store_id)
    navigate(`/products/${product.id}`, {
      replace,
      state: {
        backgroundLocation: replace ? stripRouteSheet(location, "tracking") : location,
        returnTo: location.pathname,
        locationIds: locationIds.length ? locationIds : undefined,
        preview: {
          product,
          storeName: store?.name,
          storeCode: store?.code,
          storeLogoUrl: store?.logo_url,
          categoryName: categories.find(({ id }) => id === product.category_id)?.name
        }
      }
    })
  }

  // Заменяет шаг редактора в истории при переходе к товару.
  function openTrackedProduct(productId: number) {
    if (trackingProduct?.id === productId) openProduct(trackingProduct, true)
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
      const validLocationIds = new Set(
        locations
          .filter((item) => storeIds.length === 0 || storeIds.includes(item.store_id))
          .map(({ id }) => id)
      )
      return {
        ...current,
        storeIds,
        locationIds: current.locationIds.filter((id) => validLocationIds.has(id))
      }
    })
  }

  // При движении вниз уводим панель вместе с товарами, при движении вверх возвращаем.
  function scrollCatalog(root: HTMLDivElement) {
    const top = Math.max(0, Math.min(root.scrollTop, root.scrollHeight - root.clientHeight))
    const panel = toolbarRef.current
    if (panel && top !== scrollPositionRef.current) {
      const reveal = top < scrollPositionRef.current
      // На старте сдвиг совпадает с прокруткой, дальше плавно меняем направление.
      const height = panel.offsetHeight
      panel.toggleAttribute("data-animate", reveal || top > height)
      panel.style.setProperty("--offset", reveal ? "0px" : -Math.min(top, height) + "px")
    }
    scrollPositionRef.current = top
  }

  // Сбрасывает прокрутку перед сменой состава каталога.
  function resetCatalogScroll() {
    if (scrollRef.current) scrollRef.current.scrollTop = 0
    toolbarRef.current?.style.removeProperty("--offset")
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
      </div>

      <div
        className={styles.catalogBody}
        ref={scrollRef}
        onScroll={(event) => { scrollCatalog(event.currentTarget) }}
        role="region"
        aria-label="Каталог"
      >
        <div className={styles.toolbar} ref={toolbarRef}>
          <div className={styles.cityRow}>
            <span><LocationIcon aria-hidden="true" />{city?.name ?? "Город"}</span>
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
        </div>
        <div className={styles.topLoaderArea}>
          <AnimatePresence>{showLoading && <TopLoader />}</AnimatePresence>
        </div>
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
              const store = storeById.get(product.store_id)
              const storeName = storeNames.get(product.store_id) ?? "Магазин"
              return (
                <div className={styles.card} key={product.id}>
                  <button
                    className={styles.productButton}
                    type="button"
                    onClick={() => openProduct(product)}
                    aria-label={`Открыть товар ${product.name}`}
                  >
                    <div className={styles.imageFrame}>
                      {hasDiscount && (
                        <span className={styles.discount}>−{priceFormatter.format(discount)}%</span>
                      )}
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
                      <span className={price === null ? styles.priceHint : hasDiscount ? `${styles.currentPrice} ${styles.salePrice}` : styles.currentPrice}>
                        {price === null ? missingPriceLabel(product.price_status) : `${priceFormatter.format(price)} ₽`}
                      </span>
                      {hasDiscount && previousPrice !== null && price !== null && previousPrice > price && (
                        <span className={styles.oldPrice}>{priceFormatter.format(previousPrice)} ₽</span>
                      )}
                      {product.price_unit && <span className={styles.priceUnit}>за {product.price_unit}</span>}
                    </div>
                    {product.loyalty_card && <div className={styles.loyaltyCard}>Цена по карте</div>}
                    <div className={styles.store}>
                      <StoreLogo code={store?.code} name={storeName} logoUrl={store?.logo_url} className={styles.catalogStoreLogo} />
                      <span>{storeName}</span>
                    </div>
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
          <button type="button" className={styles.applyButton} onClick={applyDraftFilters} disabled={catalogScanAllLocations && (filtersLoading || filtersError)}>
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
                <StoreLogo code={store.code} name={store.name} logoUrl={store.logo_url} className={styles.storeLogo} />
                {store.name}
              </label>
            ))}
          </fieldset>
          <fieldset className={styles.filterGroup}>
            <legend>Категории</legend>
            <CategoryFilter categories={categories} selectedIds={draftFilters.categoryIds}
              onSelectionChange={(categoryIds) => setDraftFilters((current) => ({ ...current, categoryIds }))} />
          </fieldset>
          {catalogScanAllLocations && (
            <fieldset className={styles.filterGroup}>
              <legend>Адреса</legend>
              {filtersError && <div className={styles.locationStatus}>
                Не удалось загрузить фильтры каталога. <button type="button" onClick={() => void retryFilters()}>Повторить</button>
              </div>}
              {filtersLoading && showFiltersLoading && <div className={styles.locationStatus} aria-busy="true">Загружаем адреса</div>}
              <SearchCheckboxList
                options={locations
                  .filter(({ store_id }) => draftFilters.storeIds.length === 0 || draftFilters.storeIds.includes(store_id))
                  .map(({ id, address, store_id, is_active }) => ({
                    id,
                    disabled: !is_active,
                    label: `${storeNames.get(store_id) ?? stores.find((store) => store.id === store_id)?.name ?? "Магазин"} · ${storeAddress(address, is_active)}`
                  }))}
                selectedIds={draftFilters.locationIds}
                onSelectionChange={(locationIds) => setDraftFilters((current) => ({ ...current, locationIds }))}
                searchLabel="Поиск по адресам"
                searchPlaceholder="Поиск по адресам"
                listLabel="Адреса магазинов"
                emptyMessage="Адреса не найдены"
                showEmptyMessage={!filtersLoading && !filtersError}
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
