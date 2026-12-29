import { AnimatePresence, useIsPresent } from "framer-motion"
import { useEffect, useEffectEvent, useRef, useState } from "react"
import { useLocation, useNavigate, useParams } from "react-router-dom"
import ChevronDownIcon from "../../assets/icons/chevron-down.svg?react"
import StoreLogo from "../../components/StoreLogo/StoreLogo"
import TopLoader from "../../components/Loading/TopLoader"
import TelegramBackButtonController from "../../components/TelegramBackButton/TelegramBackButtonController"
import { useRouteSheet } from "../../hooks/useRouteSheet"
import { useTrackingState } from "../../contexts/TrackingContext"
import { useToast } from "../../contexts/ToastContext"
import { useCity } from "../../contexts/CityContext"
import { ApiError } from "../../services/api"
import { formatRelativeTime } from "../../services/relativeTime"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"
import { fetchCategories, fetchStores, missingPriceLabel, type Product, type Store } from "../CatalogPage/catalog.api"
import TrackingEditor, { type TrackingTarget } from "../TrackingPage/TrackingEditor"
import { fetchProduct, fetchProductOfferRefresh, type ProductDetail, type ProductOffer } from "./product.api"
import styles from "./ProductPage.module.css"

type LocationState = {
  returnTo?: string
  locationIds?: number[]
  preview?: { product: Product, storeName?: string, storeCode?: string, storeLogoUrl?: string | null, categoryName?: string }
}

type OfferScope = "favorites" | "selected"

// Форматирует цену товара для карточки.
function formatPrice(price: number | null) {
  return price === null || price <= 0 ? "Нет данных о цене" : `${new Intl.NumberFormat("ru-RU").format(price)} ₽`
}

type ProductOffersSectionProps = {
  title: string
  offers: ProductOffer[]
  checked: number
  total: number
  refreshing: boolean
  busy: boolean
  initialLoading: boolean
  retryAvailable: boolean
  emptyMessage: string
  onRefresh: () => void
}

// Показывает предложения, их свежесть и состояние дозагрузки для одного набора адресов.
function ProductOffersSection({
  title,
  offers,
  checked,
  total,
  refreshing,
  busy,
  initialLoading,
  retryAvailable,
  emptyMessage,
  onRefresh
}: ProductOffersSectionProps) {
  const remaining = Math.max(0, total - checked)
  const availableOffers = offers.filter((offer) => offer.in_stock === true)
  const noAvailableOffers = total > 0 && offers.length === total && offers.every((offer) => offer.in_stock === false)
  return (
    <div className={styles.section} role="region" aria-label={title}>
      <div className={styles.sectionTitle} role="heading" aria-level={2}>{title}</div>
      {initialLoading ? (
        <div className={styles.skeletonLineShort} aria-hidden="true" />
      ) : (
        <div className={styles.coverage}>
          {total === 0
            ? emptyMessage
            : checked === 0
              ? "Нет актуальных данных. Нажмите «Обновить»."
              : `Актуальные данные по ${checked} из ${total} точек`}
        </div>
      )}
      {availableOffers.map((offer) => (
        <div className={styles.offer} key={offer.location_id}>
          <div className={styles.offerDetails}>
            <div className={styles.offerAddress}>{offer.address}</div>
            {offer.in_stock === true && (
              <div className={`${styles.offerPrices} ${styles.copyable}`}>
                <span className={styles.offerCurrentPrice}>{formatPrice(offer.current_price)}</span>
                {offer.current_price !== null && offer.current_price > 0 && offer.previous_price !== null && offer.previous_price > offer.current_price && (
                  <span className={styles.offerOldPrice}>{formatPrice(offer.previous_price)}</span>
                )}
                {offer.current_price !== null && offer.current_price > 0 && offer.discount_percent !== null && offer.discount_percent > 0 && (
                  <span className={styles.offerDiscount}>−{new Intl.NumberFormat("ru-RU").format(offer.discount_percent)}%</span>
                )}
                {offer.price_unit && <span className={styles.offerUnit}>за {offer.price_unit}</span>}
              </div>
            )}
            {offer.loyalty_card && <div className={styles.offerLoyalty}>Цена по карте</div>}
          </div>
          <div className={styles.offerMeta}>
            <span className={styles.offerStock} data-available={offer.in_stock === true}>
              {offer.in_stock === true && <span className={styles.availabilityDot} />}
              {offer.in_stock === true ? "В наличии" : offer.in_stock === false ? "Нет в наличии" : "Нет информации по адресу"}
            </span>
            {offer.quantity !== null && offer.quantity !== undefined && (
              <span className={styles.offerQuantity}>Остаток: {new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 3 }).format(offer.quantity)}</span>
            )}
            {offer.last_checked && (
              <time className={styles.offerUpdated} dateTime={offer.last_checked}>
                {formatRelativeTime(offer.last_checked)}
              </time>
            )}
          </div>
        </div>
      ))}
      {!initialLoading && noAvailableOffers && (
        <div className={styles.coverage}>В проверенных магазинах товар не найден.</div>
      )}
      {Array.from({ length: refreshing ? Math.min(remaining, 3) : initialLoading ? 1 : 0 }, (_, index) => (
        <div className={`${styles.offer} ${styles.offerSkeleton}`} key={`pending-${index}`} aria-hidden="true">
          <div className={styles.offerDetails}>
            <div className={styles.skeletonLine} />
            <div className={styles.skeletonLineShort} />
          </div>
          <div className={styles.offerSkeletonMeta}>
            <div className={styles.skeletonLineShort} />
          </div>
        </div>
      ))}
      {refreshing ? (
        <span className={styles.refreshProgress} role="status">Проверяем адреса…</span>
      ) : total > checked || retryAvailable ? (
        <button className={styles.textAction} type="button" onClick={onRefresh} disabled={busy}>
          {retryAvailable ? "Повторить" : checked === 0 ? "Обновить" : "Показать все"}
        </button>
      ) : null}
    </div>
  )
}

// Проверяет, что путь возврата ведёт на допустимую страницу приложения.
function isSafeReturnPath(path: string | undefined) {
  return path === "/" || path === "/tracking" || path === "/profile" || path === "/notifications"
}

// Загружает сведения о товаре и показывает карточку с отслеживанием.
export default function ProductPage() {
  const { favoritesVersion, catalogScanAllLocations } = useCity()
  const { productId = "" } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const isPresent = useIsPresent()
  const { showToast } = useToast()
  const { trackedProductIds, productRules, isLoading: trackingLoading } = useTrackingState()
  const [product, setProduct] = useState<ProductDetail | null>(null)
  // Хранит данные сети, к которой относится открытый товар.
  const [store, setStore] = useState<Store | null>(null)
  const [categoryName, setCategoryName] = useState("")
  const [status, setStatus] = useState<"loading" | "ready" | "not-found" | "error">("loading")
  const showLoading = useDelayedLoading(status === "loading")
  const { open: trackOpen, setOpen: setTrackOpen } = useRouteSheet("tracking")
  // Состояние ручной проверки адресов и действия после ошибки.
  const [refreshingScope, setRefreshingScope] = useState<OfferScope | null>(null)
  const [retryScopes, setRetryScopes] = useState<OfferScope[]>([])
  // Поздний ответ предыдущего запуска не меняет открытую карточку.
  const refreshRun = useRef(0)
  const routeState = location.state as LocationState | null
  const returnTo = routeState?.returnTo
  const selectedLocationIds = catalogScanAllLocations && routeState?.locationIds?.length ? routeState.locationIds : undefined
  const selectedLocationKey = selectedLocationIds ? [...selectedLocationIds].sort((a, b) => a - b).join(",") : ""
  const priceFavoritesVersion = selectedLocationKey ? 0 : favoritesVersion
  const preview = String(routeState?.preview?.product.id) === productId ? routeState?.preview : undefined
  // Читаем подсказки для первого показа без повторной загрузки при смене шторки.
  const readPreview = useEffectEvent(() => preview)
  const displayedProduct = product ?? preview?.product
  const previewStore = !product || product.store_id === preview?.product.store_id ? preview?.storeName : undefined
  const previewCategory = !product || product.category_id === preview?.product.category_id ? preview?.categoryName : undefined
  const displayedStore = previewStore ?? store?.name ?? ""
  const previewStoreCode = !product || product.store_id === preview?.product.store_id ? preview?.storeCode : undefined
  const previewStoreLogoUrl = !product || product.store_id === preview?.product.store_id ? preview?.storeLogoUrl : undefined
  const displayedStoreCode = previewStoreCode ?? store?.code
  const displayedStoreLogoUrl = previewStoreLogoUrl ?? store?.logo_url
  const displayedCategory = previewCategory ?? categoryName
  const isTracked = displayedProduct !== undefined && trackedProductIds.has(displayedProduct.id)
  const favoriteOffers = product?.favorite_offers ?? product?.offers ?? []
  const selectedOffers = product?.selected_offers ?? []
  const priceSource = product ?? preview?.product
  const price = priceSource?.current_price ?? null
  const previousPrice = priceSource?.previous_price ?? null
  const discount = priceSource?.discount_percent ?? null

  // Останавливает обновление наличия при закрытии карточки или редактора.
  useEffect(function stopOfferRefreshWhenHidden() {
    if (!isPresent || trackOpen) {
      refreshRun.current += 1
      setRefreshingScope(null)
    }
  }, [isPresent, trackOpen])

  // Закрывает прямую ссылку на редактор, если товар не найден.
  useEffect(function closeTrackingSheetWithoutProduct() {
    if (trackOpen && status !== "loading" && !product && !preview) setTrackOpen(false)
  }, [preview, product, setTrackOpen, status, trackOpen])

  // Загружает данные товара, пока открыта карточка.
  useEffect(function loadProduct() {
    let active = true
    const preview = readPreview()
    const locationIds = selectedLocationKey ? selectedLocationKey.split(",").map(Number) : undefined
    refreshRun.current += 1
    setStatus("loading")
    setProduct(null)
    setStore(null)
    setCategoryName("")
    setRefreshingScope(null)
    setRetryScopes([])

    // Дополняет карточку названиями магазина и категории.
    async function loadRelatedProductInfo(item: ProductDetail) {
      const [storesResult, categoriesResult] = await Promise.allSettled([
        preview?.storeCode && item.store_id === preview.product.store_id ? [] : fetchStores(),
        (preview?.categoryName && item.category_id === preview.product.category_id) || item.category_id === null
          ? [] : fetchCategories([item.store_id])
      ])
      if (!active) return
      const stores: Store[] = storesResult.status === "fulfilled" ? storesResult.value : []
      const categories = categoriesResult.status === "fulfilled" ? categoriesResult.value : []
      const store = stores.find((itemStore) => itemStore.id === item.store_id)
      setStore(store ?? null)
      setCategoryName(categories.find((category) => category.id === item.category_id)?.name ?? "")
      setStatus("ready")
    }

    // Загружает товар и обрабатывает ошибки запроса.
    async function loadProductDetails() {
      try {
        const item = await fetchProduct(productId, locationIds)
        if (!active) return
        setProduct(item)
        await loadRelatedProductInfo(item)
      } catch (error) {
        if (!active) return
        setStatus(error instanceof ApiError && error.status === 404 ? "not-found" : "error")
      }
    }

    void loadProductDetails()

    // Игнорирует запоздавший ответ после закрытия карточки.
    return function ignoreProductResponse() {
      active = false
      refreshRun.current += 1
    }
  }, [productId, selectedLocationKey, priceFavoritesVersion])

  // Возвращает к предыдущему списку или открывает каталог при прямом входе.
  function goBack() {
    refreshRun.current += 1
    if (isSafeReturnPath(returnTo)) navigate(-1)
    else navigate("/", { replace: true })
  }

  // Последовательно обновляет данные по одной точке и показывает итоговые ошибки.
  async function refreshOffers(scope: OfferScope) {
    if (!product || refreshingScope || !isPresent || trackOpen) return
    const runId = ++refreshRun.current
    setRefreshingScope(scope)
    setRetryScopes((current) => current.filter((item) => item !== scope))
    let afterLocationId = 0
    let failed = 0
    try {
      // Сервер пропускает свежие адреса и продолжает только выбранный набор.
      let remaining = scope === "favorites"
        ? Math.max(0, product.total_locations - product.checked_locations)
        : Math.max(0, (product.selected_total_locations ?? 0) - (product.selected_checked_locations ?? 0))
      while (refreshRun.current === runId && remaining > 0) {
        const result = await fetchProductOfferRefresh(
          productId,
          scope,
          selectedLocationIds,
          afterLocationId
        )
        if (refreshRun.current !== runId) return
        if (result.remaining_locations > 0 && result.after_location_id <= afterLocationId) {
          throw new Error("Проверка адресов не продвинулась")
        }
        setProduct(result.product)
        afterLocationId = result.after_location_id
        failed += result.failed_locations
        remaining = result.remaining_locations
      }
      if (refreshRun.current === runId && failed > 0) {
        setRetryScopes((current) => [...current, scope])
        showToast({ message: `Не удалось обновить данные по ${failed} точкам`, type: "error" })
      }
    } catch (error) {
      if (refreshRun.current === runId) {
        setRetryScopes((current) => [...current, scope])
        showToast({ message: error instanceof ApiError && error.status === 503 ? "Источник данных временно недоступен. Попробуйте позже" : "Не удалось обновить наличие и цены", type: "error" })
      }
    } finally {
      if (refreshRun.current === runId) setRefreshingScope(null)
    }
  }
  const targets: TrackingTarget[] = displayedProduct
    ? [{ type: "product", id: displayedProduct.id, name: displayedProduct.name, storeName: displayedStore ?? "", storeCode: displayedStoreCode, storeLogoUrl: displayedStoreLogoUrl, imageUrl: displayedProduct.image_url }]
    : []
  if (displayedProduct?.category_id && displayedCategory) {
    targets.push({ type: "category", id: displayedProduct.category_id, name: displayedCategory })
  }

  return (
    <main className={styles.sheet}>
      {isPresent && !trackOpen && <TelegramBackButtonController onBack={goBack} />}
      <header className={styles.header}>
        <button className={styles.back} type="button" onClick={goBack} aria-label="Назад">
          <ChevronDownIcon aria-hidden="true" />
        </button>
        <div className={styles.headerTitle} role="heading" aria-level={1}>Товар</div>
        <div className={styles.topLoaderArea}>
          <AnimatePresence>{showLoading && <TopLoader />}</AnimatePresence>
        </div>
      </header>
      <div className={styles.scrollArea}>
        {status === "loading" && !displayedProduct && (
          <div className={styles.skeleton} aria-label="Загружаем товар">
            <div className={styles.skeletonImage} />
            <div className={styles.skeletonLine} />
            <div className={styles.skeletonLineShort} />
          </div>
        )}
        {status === "not-found" && <div className={styles.message}>Товар не найден</div>}
        {status === "error" && <div className={styles.message}>Не удалось загрузить товар. Попробуйте вернуться и открыть его снова.</div>}

        {(status === "ready" || status === "loading") && displayedProduct && (
          <div className={styles.content}>
            <div className={!product && !displayedProduct.image_url
              ? `${styles.imageFrame} ${styles.skeletonImage}` : styles.imageFrame}>
              {displayedProduct.image_url && <img className={styles.image} src={displayedProduct.image_url} alt={displayedProduct.name} />}
            </div>
            <div className={styles.titleBlock}>
              <div className={`${styles.name} ${styles.copyable}`} role="heading" aria-level={2}>{displayedProduct.name}</div>
              <div className={`${styles.prices} ${styles.copyable}`}>
                {!priceSource
                  ? <div className={styles.skeletonLine} aria-hidden="true" />
                  : price === null
                    ? <span className={styles.priceHint}>{missingPriceLabel(priceSource.price_status)}</span>
                    : <span className={(discount ?? 0) > 0 ? `${styles.currentPrice} ${styles.salePrice}` : styles.currentPrice}>{formatPrice(price)}</span>}
                {price !== null && previousPrice !== null && previousPrice > price && (
                  <span className={styles.oldPrice}>{formatPrice(previousPrice)}</span>
                )}
                {discount !== null && discount > 0 && (
                  <span className={styles.discount}>−{new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(discount)}%</span>
                )}
                {priceSource?.price_unit && <span className={styles.priceUnit}>за {priceSource.price_unit}</span>}
              </div>
              {priceSource?.loyalty_card && <div className={styles.loyaltyCard}>Цена по карте</div>}
            </div>

            <div className={styles.storeLine}>
              <StoreLogo code={displayedStoreCode} name={displayedStore} logoUrl={displayedStoreLogoUrl} className={styles.storeLogo} />
              {status === "loading" && !displayedStore
                ? <div className={styles.skeletonLineShort} aria-hidden="true" />
                : <span>{displayedStore || "Магазин не указан"}</span>}
            </div>
            {status === "loading" && !displayedCategory && displayedProduct.category_id !== null
              ? <div className={styles.skeletonLineShort} aria-hidden="true" />
              : <div className={styles.category}>Категория: {displayedCategory || "Не указана"}</div>}
            {!product && <div className={styles.skeletonLine} aria-hidden="true" />}
            {product?.description && (
              <div className={styles.section}>
                <div className={styles.sectionTitle} role="heading" aria-level={2}>Описание</div>
                <div className={`${styles.description} ${styles.copyable}`}>{product.description}</div>
              </div>
            )}
            <button
              className={isTracked ? `${styles.trackButton} ${styles.tracked}` : styles.trackButton}
              type="button"
              disabled={trackingLoading || status !== "ready"}
              onClick={() => setTrackOpen(true)}
            >
              {isTracked ? "Отслеживается" : "Отслеживать"}
            </button>

            {!selectedLocationIds && (
              <ProductOffersSection
                title="Цены в избранных магазинах"
                offers={favoriteOffers}
                checked={product?.checked_locations ?? 0}
                total={product?.total_locations ?? 0}
                refreshing={refreshingScope === "favorites"}
                busy={refreshingScope !== null}
                initialLoading={!product}
                retryAvailable={retryScopes.includes("favorites")}
                emptyMessage="Выберите адреса в «Моих магазинах», чтобы проверить наличие."
                onRefresh={() => void refreshOffers("favorites")}
              />
            )}
            {selectedLocationIds && (
              <ProductOffersSection
                title="Цены в выбранных магазинах"
                offers={selectedOffers}
                checked={product?.selected_checked_locations ?? 0}
                total={product?.selected_total_locations ?? selectedLocationIds.length}
                refreshing={refreshingScope === "selected"}
                busy={refreshingScope !== null}
                initialLoading={!product}
                retryAvailable={retryScopes.includes("selected")}
                emptyMessage="Выбранные адреса не найдены в этом городе."
                onRefresh={() => void refreshOffers("selected")}
              />
            )}

          </div>
        )}

        {product && <TrackingEditor
          open={trackOpen}
          onOpenChange={setTrackOpen}
          targets={targets}
          rule={productRules.get(product.id)}
          reactivateOnSave
        />}
      </div>
    </main>
  )
}
