import { useEffect, useLayoutEffect, useRef, useState } from "react"
import { AnimatePresence } from "framer-motion"
import { useLocation, useNavigate } from "react-router-dom"
import {
  Autocomplete, Button as AriaButton, Input as AriaInput, Label, ListBox,
  ListBoxItem, Popover, SearchField, Select, SelectValue, useFilter
} from "react-aria-components"
import logo from "../../assets/logo.svg"
import magnitLogo from "../../assets/magnit.svg"
import CloseIcon from "../../assets/icons/close.svg?react"
import FilterIcon from "../../assets/icons/filter.svg?react"
import SearchIcon from "../../assets/icons/search.svg?react"
import ChevronDown from "../../assets/icons/chevron-down.svg?react"
import BottomLoader from "../../components/Loading/BottomLoader"
import TopLoader from "../../components/Loading/TopLoader"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"
import BottomSheet from "../../components/BottomSheet/BottomSheet"
import DiscountSlider from "../../components/DiscountSlider/DiscountSlider"
import RadioIndicator from "../../components/RadioIndicator/RadioIndicator"
import PageHeader from "../../components/PageHeader/PageHeader"
import TrackingEditor, { type TrackingTarget } from "../TrackingPage/TrackingEditor"
import { useTrackingState } from "../../contexts/TrackingContext"
import { defaultCatalogFilters, useCatalog } from "../../contexts/CatalogContext"
import type { CatalogFilters } from "./catalog.api"
import type { Product } from "./catalog.api"
import styles from "./CatalogPage.module.css"
import { useCity } from "../../contexts/CityContext"

const priceFormatter = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 })

// Показывает каталог, поиск, фильтры и действия отслеживания товаров.
export default function CatalogPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const { contains } = useFilter({ sensitivity: "base" })
  const { trackedProductIds, productRules, isLoading: isTrackingLoading } = useTrackingState()
  const {
    products, stores, categories, filters, isLoading, isLoadingMore,
    loadMoreError, error, scrollPositionRef, pages, page, loadNextPage, applyFilters, setSearch, initialize
  } = useCatalog()
  const { city, status: cityStatus, setPickerOpen, setFavoritesOpen } = useCity()
  const catalogLoading = isLoading || cityStatus === "loading"
  const showLoading = useDelayedLoading(catalogLoading)
  const showMoreLoading = useDelayedLoading(isLoadingMore)
  const [isFilterOpen, setIsFilterOpen] = useState(false)
  const [draftFilters, setDraftFilters] = useState<CatalogFilters>(defaultCatalogFilters)
  const [searchValue, setSearchValue] = useState(filters.search)
  const [trackingProduct, setTrackingProduct] = useState<Product | null>(null)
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

  const categoryList = categories.filter((category) =>
    draftFilters.storeIds.length === 0 || draftFilters.storeIds.includes(category.store_id))
  const trackingCategory = categories.find(({ id }) => id === trackingProduct?.category_id)
  const storeNames = new Map(stores.map((store) => [store.id, store.name]))
  const trackingTargets: TrackingTarget[] = trackingProduct
    ? [{ type: "product", id: trackingProduct.id, name: trackingProduct.name, storeName: storeNames.get(trackingProduct.store_id), imageUrl: trackingProduct.image_url }]
    : []
  if (trackingCategory) {
    trackingTargets.push({ type: "category", id: trackingCategory.id, name: trackingCategory.name, storeName: storeNames.get(trackingCategory.store_id) })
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
    setIsFilterOpen(true)
  }

  // Переключает магазин и сбрасывает несовместимую категорию.
  function changeStore(storeId: number) {
    setDraftFilters((current) => {
      const storeIds = current.storeIds.includes(storeId)
        ? current.storeIds.filter((id) => id !== storeId)
        : [...current.storeIds, storeId]
      const category = categories.find(({ id }) => id === current.categoryId)
      return {
        ...current,
        storeIds,
        categoryId: category && (storeIds.length === 0 || storeIds.includes(category.store_id)) ? category.id : null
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
    setIsFilterOpen(false)
  }

  // Сбрасывает фильтры и поиск к значениям по умолчанию.
  function resetFilters() {
    setDraftFilters(defaultCatalogFilters)
    setSearchValue("")
    resetCatalogScroll()
    void applyFilters(defaultCatalogFilters)
    setIsFilterOpen(false)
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
        <PageHeader title="Продукты Даром" brand leading={<img className={styles.logo} src={logo} alt="" />} />
        <div className={styles.cityRow}>
          <span>{city?.name ?? "Город"}</span>
          <button className={styles.cityButton} type="button" onClick={() => setPickerOpen(true)}>
            Изменить
          </button>
          <button className={styles.cityButton} type="button" onClick={() => setFavoritesOpen(true)} disabled={!city}>
            Мои магазины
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
                        <img className={styles.catalogStoreLogo} src={magnitLogo} alt="" />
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
                    onClick={() => setTrackingProduct(product)}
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

      <BottomSheet open={isFilterOpen} onOpenChange={setIsFilterOpen} title="Фильтры">
        <div className={styles.filters}>
          <fieldset className={styles.filterGroup}>
            <legend>Магазины</legend>
            {stores.map((store) => (
              <label className={styles.checkbox} key={store.id}>
                <input
                  type="checkbox"
                  checked={draftFilters.storeIds.includes(store.id)}
                  onChange={() => changeStore(store.id)}
                />
                {store.name.toLocaleLowerCase("ru").includes("магнит") && (
                  <img className={styles.storeLogo} src={magnitLogo} alt="" />
                )}
                {store.name}
              </label>
            ))}
          </fieldset>
          <Select
            className={styles.filterGroup}
            value={draftFilters.categoryId ?? "all"}
            onChange={(key) => setDraftFilters((current) => ({
              ...current,
              categoryId: typeof key === "number" ? key : null
            }))}
          >
            <Label>Категория</Label>
            <AriaButton className={styles.categoryControl}>
              <SelectValue className={styles.categoryValue} />
              <ChevronDown className={styles.categoryArrow} aria-hidden="true" />
            </AriaButton>
            <Popover placement="bottom" className={styles.categoryMenu}>
              <Autocomplete filter={contains}>
                <SearchField aria-label="Поиск по категориям" className={styles.categorySearchField}>
                  <AriaInput className={styles.categorySearch} placeholder="Поиск по категориям" />
                  <AriaButton slot="clear" className={styles.categorySearchClear} aria-label="Очистить поиск по категориям">
                    <CloseIcon aria-hidden="true" />
                  </AriaButton>
                </SearchField>
                <ListBox
                  className={styles.categoryOptions}
                  aria-label="Категории"
                  renderEmptyState={() => <div className={styles.categoryEmpty}>Категории не найдены</div>}
                >
                  <ListBoxItem id="all">Все категории</ListBoxItem>
                  {categoryList.map((category) => (
                    <ListBoxItem key={category.id} id={category.id}>
                      {category.name}
                    </ListBoxItem>
                  ))}
                </ListBox>
              </Autocomplete>
            </Popover>
          </Select>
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
          <div className={styles.filterActions}>
            <button type="button" className={styles.resetButton} onClick={resetFilters}>
              Сбросить
            </button>
            <button type="button" className={styles.applyButton} onClick={applyDraftFilters}>
              Показать товары
            </button>
          </div>
        </div>
      </BottomSheet>
      <TrackingEditor
        open={trackingProduct !== null}
        onOpenChange={(open) => { if (!open) setTrackingProduct(null) }}
        targets={trackingTargets}
        rule={trackingProduct ? productRules.get(trackingProduct.id) : undefined}
        reactivateOnSave
      />
    </div>
  )
}
