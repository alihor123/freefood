import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import logo from "../../assets/logo.svg"
import CloseIcon from "../../assets/icons/close.svg?react"
import FilterIcon from "../../assets/icons/filter.svg?react"
import SearchIcon from "../../assets/icons/search.svg?react"
import BottomLoader from "../../components/Loading/BottomLoader"
import BottomSheet from "../../components/BottomSheet/BottomSheet"
import DiscountSlider from "../../components/DiscountSlider/DiscountSlider"
import NotificationsButton from "../../components/Notifications/NotificationsButton"
import TrackingEditor, { type TrackingTarget } from "../TrackingPage/TrackingEditor"
import { defaultCatalogFilters, useCatalog } from "./CatalogContext"
import type { CatalogFilters } from "./catalog.api"
import type { Product } from "./catalog.api"
import styles from "./CatalogPage.module.css"

const priceFormatter = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 })

export default function CatalogPage() {
  const navigate = useNavigate()
  const {
    products, stores, categories, filters, isLoading, isLoadingMore,
    loadMoreError, error, scrollPositionRef, pages, page, loadNextPage, applyFilters, setSearch, initialize
  } = useCatalog()
  const [isFilterOpen, setIsFilterOpen] = useState(false)
  const [draftFilters, setDraftFilters] = useState<CatalogFilters>(filters)
  const [searchValue, setSearchValue] = useState(filters.search)
  const [trackingProduct, setTrackingProduct] = useState<Product | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const canLoadAfterEndExitRef = useRef(true)

  useEffect(() => setDraftFilters(filters), [filters])
  useEffect(() => setSearchValue(filters.search), [filters.search])
  useEffect(() => { void initialize() }, [initialize])

  useLayoutEffect(() => {
    const root = scrollRef.current
    if (!root) return

    root.scrollTop = scrollPositionRef.current
  }, [scrollPositionRef])

  // После успешной страницы разрешаем догрузку, даже если маркер ещё в области видимости.
  useEffect(() => { canLoadAfterEndExitRef.current = true }, [page])

  useEffect(() => {
    const root = scrollRef.current
    const target = endRef.current
    if (!root || !target || isLoading || page >= pages) return

    const observer = new IntersectionObserver((entries) => {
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
    }, { root, rootMargin: "0px 0px 240px 0px" })
    observer.observe(target)
    return () => observer.disconnect()
  }, [isLoading, isLoadingMore, page, pages, loadNextPage])

  const storeNames = useMemo(() => new Map(stores.map((store) => [store.id, store.name])), [stores])
  const categoryList = categories.filter((category) =>
    draftFilters.storeIds.length === 0 || draftFilters.storeIds.includes(category.store_id))
  const trackingCategory = categories.find(({ id }) => id === trackingProduct?.category_id)
  const trackingTargets: TrackingTarget[] = trackingProduct
    ? [{ type: "product", id: trackingProduct.id, name: trackingProduct.name, storeName: storeNames.get(trackingProduct.store_id), imageUrl: trackingProduct.image_url }]
    : []
  if (trackingCategory) {
    trackingTargets.push({ type: "category", id: trackingCategory.id, name: trackingCategory.name, storeName: storeNames.get(trackingCategory.store_id) })
  }

  const submitSearch = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (scrollRef.current) scrollRef.current.scrollTop = 0
    scrollPositionRef.current = 0
    canLoadAfterEndExitRef.current = true
    void setSearch(searchValue.trim())
  }

  const changeStore = (storeId: number) => {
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

  const apply = () => {
    if (scrollRef.current) scrollRef.current.scrollTop = 0
    scrollPositionRef.current = 0
    canLoadAfterEndExitRef.current = true
    void applyFilters({ ...draftFilters, search: searchValue.trim() })
    setIsFilterOpen(false)
  }

  const reset = () => {
    setDraftFilters(defaultCatalogFilters)
    setSearchValue("")
    if (scrollRef.current) scrollRef.current.scrollTop = 0
    scrollPositionRef.current = 0
    canLoadAfterEndExitRef.current = true
    void applyFilters(defaultCatalogFilters)
    setIsFilterOpen(false)
  }

  const clearSearch = () => {
    setSearchValue("")
    if (scrollRef.current) scrollRef.current.scrollTop = 0
    scrollPositionRef.current = 0
    canLoadAfterEndExitRef.current = true
    void setSearch("")
  }

  return (
    <div className={styles.page}>
      <div className={styles.heading}>
        <header className={styles.header}>
          <img className={styles.logo} src={logo} alt="" />
          <div className={styles.brand} role="heading" aria-level={1}>Продукты Даром</div>
          <NotificationsButton />
        </header>
        <form className={styles.search} onSubmit={submitSearch} role="search">
          <button type="submit" className={styles.clearSearch} aria-label="Найти">
            <SearchIcon className={styles.searchIcon} aria-hidden="true" />
          </button>
          <input value={searchValue} onChange={(event) => setSearchValue(event.target.value)} placeholder="Поиск товаров" aria-label="Поиск товаров" enterKeyHint="search" maxLength={200} />
          {searchValue && <button type="button" className={styles.clearSearch} onClick={clearSearch} aria-label="Очистить поиск">
            <CloseIcon className={styles.searchIcon} aria-hidden="true" />
          </button>}
        </form>
        <div className={styles.titleRow}>
          <div className={styles.sectionTitle} id="catalog-title" role="heading" aria-level={2}>Каталог</div>
          <button className={styles.filterButton} type="button" onClick={() => {
            setDraftFilters(filters)
            setIsFilterOpen(true)
          }} aria-label="Открыть фильтры">
            <FilterIcon aria-hidden="true" />
          </button>
        </div>
      </div>

      <section className={styles.catalogBody} ref={scrollRef} onScroll={(event) => { scrollPositionRef.current = event.currentTarget.scrollTop }} aria-labelledby="catalog-title">
        {isLoading && <div className={styles.grid} aria-label="Загружаем товары" aria-busy="true">
          {Array.from({ length: 8 }, (_, index) => <article className={styles.card} key={index} aria-hidden="true">
            <div className={`${styles.imageFrame} ${styles.skeletonImage}`} />
            <div className={styles.details}><div className={`${styles.skeletonLine} ${styles.skeletonName}`} /><div className={`${styles.skeletonLine} ${styles.skeletonPrice}`} /><div className={`${styles.skeletonLine} ${styles.skeletonStore}`} /></div>
          </article>)}
        </div>}
        {!isLoading && error && <div className={styles.state}><p className={styles.message}>Каталог недоступен</p></div>}
        {!isLoading && !error && products.length === 0 && <div className={styles.state}><p className={styles.message}>Товары не найдены</p></div>}
        {!isLoading && !error && products.length > 0 && <>
          <div className={styles.grid}>
            {products.map((product) => {
              const price = product.current_price
              const previousPrice = product.previous_price
              const discount = product.discount_percent
              const hasDiscount = discount !== null && discount > 0
              const storeName = storeNames.get(product.store_id) ?? "Магазин"
              return <article className={styles.card} key={product.id}>
                <button className={styles.productButton} type="button" onClick={() => navigate(`/products/${product.id}`, { state: { returnTo: "/" } })} aria-label={`Открыть товар ${product.name}`}>
                  <div className={styles.imageFrame}>{product.image_url && <img className={styles.productImage} src={product.image_url} alt="" loading="lazy" onError={(event) => { event.currentTarget.hidden = true }} />}</div>
                  <div className={styles.details}>
                    <div className={styles.name}>{product.name}</div>
                    <div className={styles.prices}><span className={hasDiscount ? `${styles.currentPrice} ${styles.salePrice}` : styles.currentPrice}>{price === null ? "Цена не указана" : `${priceFormatter.format(price)} ₽`}</span>{hasDiscount && previousPrice !== null && price !== null && previousPrice > price && <span className={styles.oldPrice}>{priceFormatter.format(previousPrice)} ₽</span>}{hasDiscount && <span className={styles.discount}>−{priceFormatter.format(discount)}%</span>}</div>
                    <div className={styles.store}>{storeName}</div>
                    {product.in_stock === false && <div className={styles.availability}>Нет в наличии</div>}
                  </div>
                </button>
                <button className={styles.trackButton} type="button" onClick={() => setTrackingProduct(product)}>Отслеживать</button>
              </article>
            })}
          </div>
          <div ref={endRef} className={styles.endMarker} aria-hidden="true" />
          {isLoadingMore && <BottomLoader />}
          {loadMoreError && <div className={styles.loadError}>Не удалось загрузить следующие товары. Прокрутите каталог вверх и вернитесь вниз, чтобы повторить.</div>}
        </>}
      </section>

      <BottomSheet open={isFilterOpen} onOpenChange={setIsFilterOpen} title="Фильтры">
        <div className={styles.filters}>
          <fieldset className={styles.filterGroup}><legend>Магазины</legend>{stores.map((store) => <label className={styles.checkbox} key={store.id}><input type="checkbox" checked={draftFilters.storeIds.includes(store.id)} onChange={() => changeStore(store.id)} />{store.name}</label>)}</fieldset>
          <label className={styles.filterGroup}>Категория<select value={draftFilters.categoryId ?? ""} onChange={(event) => setDraftFilters((current) => ({ ...current, categoryId: event.target.value ? Number(event.target.value) : null }))}><option value="">Все категории</option>{categoryList.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</select></label>
          <div className={styles.filterGroup}><DiscountSlider value={draftFilters.minDiscountPercent ?? 0} onChange={(value) => setDraftFilters((current) => ({ ...current, minDiscountPercent: value || null }))} min={0} label="Скидка от" /></div>
          <label className={styles.filterGroup}>Сортировка<select value={draftFilters.sort} onChange={(event) => setDraftFilters((current) => ({ ...current, sort: event.target.value as CatalogFilters["sort"] }))}><option value="discount_desc">Сначала с большей скидкой</option><option value="price_asc">Сначала дешевле</option><option value="price_desc">Сначала дороже</option><option value="recently_checked">Недавно проверенные</option></select></label>
          <div className={styles.filterActions}><button type="button" className={styles.resetButton} onClick={reset}>Сбросить</button><button type="button" className={styles.applyButton} onClick={apply}>Показать товары</button></div>
        </div>
      </BottomSheet>
      <TrackingEditor open={trackingProduct !== null} onOpenChange={(open) => { if (!open) setTrackingProduct(null) }} targets={trackingTargets} />
    </div>
  )
}
