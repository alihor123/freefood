import { AnimatePresence, useIsPresent } from "framer-motion"
import { useEffect, useRef, useState } from "react"
import { useLocation, useNavigate, useParams } from "react-router-dom"
import ChevronDownIcon from "../../assets/icons/chevron-down.svg?react"
import magnitLogo from "../../assets/magnit.svg"
import TopLoader from "../../components/Loading/TopLoader"
import TelegramBackButtonController from "../../components/TelegramBackButton/TelegramBackButtonController"
import { useTrackingState } from "../../contexts/TrackingContext"
import { useToast } from "../../contexts/ToastContext"
import { ApiError } from "../../services/api"
import { formatRelativeTime } from "../../services/relativeTime"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"
import { fetchCategories, fetchStores, type Product } from "../CatalogPage/catalog.api"
import TrackingEditor, { type TrackingTarget } from "../TrackingPage/TrackingEditor"
import { fetchProduct, fetchProductOfferRefresh, type ProductDetail } from "./product.api"
import styles from "./ProductPage.module.css"

type LocationState = {
  returnTo?: string
  preview?: { product: Product, storeName?: string, categoryName?: string }
}

// Форматирует цену товара для карточки.
function formatPrice(price: number | null) {
  return price === null ? "Нет данных о цене" : `${new Intl.NumberFormat("ru-RU").format(price)} ₽`
}

// Проверяет, что путь возврата ведёт на допустимую страницу приложения.
function isSafeReturnPath(path: string | undefined) {
  return path === "/" || path === "/tracking" || path === "/profile" || path === "/notifications"
}

// Загружает сведения о товаре и показывает карточку с отслеживанием.
export default function ProductPage() {
  const { productId = "" } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const isPresent = useIsPresent()
  const { showToast } = useToast()
  const { trackedProductIds, productRules, isLoading: trackingLoading } = useTrackingState()
  const [product, setProduct] = useState<ProductDetail | null>(null)
  const [storeName, setStoreName] = useState("")
  const [categoryName, setCategoryName] = useState("")
  const [status, setStatus] = useState<"loading" | "ready" | "not-found" | "error">("loading")
  const showLoading = useDelayedLoading(status === "loading")
  const [trackOpen, setTrackOpen] = useState(false)
  // Состояние ручной проверки адресов и действия после ошибки.
  const [refreshingOffers, setRefreshingOffers] = useState(false)
  const [offersRemaining, setOffersRemaining] = useState(0)
  const [retryAvailable, setRetryAvailable] = useState(false)
  // Поздний ответ предыдущего запуска не меняет открытую карточку.
  const refreshRun = useRef(0)
  const routeState = location.state as LocationState | null
  const returnTo = routeState?.returnTo
  const preview = String(routeState?.preview?.product.id) === productId ? routeState?.preview : undefined
  const displayedProduct = product ?? preview?.product
  const previewStore = !product || product.store_id === preview?.product.store_id ? preview?.storeName : undefined
  const previewCategory = !product || product.category_id === preview?.product.category_id ? preview?.categoryName : undefined
  const displayedStore = previewStore ?? storeName
  const displayedCategory = previewCategory ?? categoryName
  const isTracked = displayedProduct !== undefined && trackedProductIds.has(displayedProduct.id)
  const offers = product?.offers ?? []
  const staleOffer = offers.length === 0 ? product?.catalog_offer : null
  const catalogProduct = preview?.product
  const previewOffer = !product && catalogProduct?.price_location_id != null && catalogProduct.price_location_address
    ? { ...catalogProduct, location_id: catalogProduct.price_location_id, address: catalogProduct.price_location_address, last_checked: catalogProduct.last_checked ?? null }
    : null
  const displayedOffers = staleOffer ? [staleOffer] : previewOffer ? [previewOffer] : offers
  let cheapestOffer: ProductDetail["offers"][number] | undefined
  for (const offer of offers) {
    if (offer.in_stock !== true || offer.current_price === null) continue
    if (!cheapestOffer || offer.current_price < (cheapestOffer.current_price ?? Infinity)) cheapestOffer = offer
  }
  const priceOffer = cheapestOffer ?? (staleOffer?.in_stock === true ? staleOffer : undefined)
  const price = product ? priceOffer?.current_price ?? null : preview?.product.current_price ?? null
  const previousPrice = product ? priceOffer?.previous_price ?? null : preview?.product.previous_price ?? null
  const discount = product ? priceOffer?.discount_percent ?? null : preview?.product.discount_percent ?? null
  const availability = product
    ? offers.some((offer) => offer.in_stock === true) || (staleOffer?.in_stock ?? (offers.length > 0 ? false : null))
    : preview?.product.in_stock ?? null

  // Останавливает обновление наличия при закрытии карточки или редактора.
  useEffect(function stopOfferRefreshWhenHidden() {
    if (!isPresent || trackOpen) {
      refreshRun.current += 1
      setRefreshingOffers(false)
    }
  }, [isPresent, trackOpen])

  // Загружает данные товара, пока открыта карточка.
  useEffect(function loadProduct() {
    let active = true
    refreshRun.current += 1
    setStatus("loading")
    setProduct(null)
    setStoreName("")
    setCategoryName("")
    setRefreshingOffers(false)
    setOffersRemaining(0)
    setRetryAvailable(false)

    // Дополняет карточку названиями магазина и категории.
    async function loadRelatedProductInfo(item: ProductDetail) {
      const [storesResult, categoriesResult] = await Promise.allSettled([
        preview?.storeName && item.store_id === preview.product.store_id ? [] : fetchStores(),
        (preview?.categoryName && item.category_id === preview.product.category_id) || item.category_id === null
          ? [] : fetchCategories([item.store_id])
      ])
      if (!active) return
      const stores = storesResult.status === "fulfilled" ? storesResult.value : []
      const categories = categoriesResult.status === "fulfilled" ? categoriesResult.value : []
      setStoreName(stores.find((store) => store.id === item.store_id)?.name ?? "")
      setCategoryName(categories.find((category) => category.id === item.category_id)?.name ?? "")
      setStatus("ready")
    }

    // Загружает товар и обрабатывает ошибки запроса.
    async function loadProductDetails() {
      try {
        const item = await fetchProduct(productId)
        if (!active) return
        setProduct(item)
        setOffersRemaining(Math.max(0, item.total_locations - item.checked_locations))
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
  }, [productId, preview])

  // Возвращает к предыдущему списку или открывает каталог при прямом входе.
  function goBack() {
    refreshRun.current += 1
    if (isSafeReturnPath(returnTo)) navigate(-1)
    else navigate("/", { replace: true })
  }

  // Последовательно обновляет данные по одной точке и показывает итоговые ошибки.
  async function refreshOffers() {
    if (!product || refreshingOffers || !isPresent || trackOpen) return
    const runId = ++refreshRun.current
    setRefreshingOffers(true)
    setRetryAvailable(false)
    let afterLocationId = 0
    let failed = 0
    try {
      // Повтор начинается с начала, а сервер сам пропускает уже свежие точки.
      let remaining = Math.max(0, product.total_locations - product.checked_locations)
      while (refreshRun.current === runId && remaining > 0) {
        const result = await fetchProductOfferRefresh(productId, afterLocationId)
        if (refreshRun.current !== runId) return
        if (result.remaining_locations > 0 && result.after_location_id <= afterLocationId) {
          throw new Error("Проверка адресов не продвинулась")
        }
        setProduct(result.product)
        afterLocationId = result.after_location_id
        failed += result.failed_locations
        remaining = result.remaining_locations
        setOffersRemaining(remaining)
      }
      if (refreshRun.current === runId && failed > 0) {
        setRetryAvailable(true)
        showToast({ message: `Не удалось обновить данные по ${failed} точкам`, type: "error" })
      }
    } catch {
      if (refreshRun.current === runId) {
        setRetryAvailable(true)
        showToast({ message: "Не удалось обновить наличие и цены", type: "error" })
      }
    } finally {
      if (refreshRun.current === runId) setRefreshingOffers(false)
    }
  }
  const targets: TrackingTarget[] = displayedProduct
    ? [{ type: "product", id: displayedProduct.id, name: displayedProduct.name, storeName: displayedStore ?? "", imageUrl: displayedProduct.image_url }]
    : []
  if (displayedProduct?.category_id && displayedCategory) {
    targets.push({ type: "category", id: displayedProduct.category_id, name: displayedCategory, storeName: displayedStore ?? "" })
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
                {!product && price === null
                  ? <div className={styles.skeletonLine} aria-hidden="true" />
                  : <span className={(discount ?? 0) > 0 ? `${styles.currentPrice} ${styles.salePrice}` : styles.currentPrice}>{formatPrice(price)}</span>}
                {price !== null && previousPrice !== null && previousPrice > price && (
                  <span className={styles.oldPrice}>{formatPrice(previousPrice)}</span>
                )}
                {discount !== null && discount > 0 && (
                  <span className={styles.discount}>−{new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(discount)}%</span>
                )}
              </div>
            </div>

            <div className={styles.storeLine}>
              {displayedStore && /магнит/i.test(displayedStore) && <img className={styles.storeLogo} src={magnitLogo} alt="" />}
              {status === "loading" && !displayedStore
                ? <div className={styles.skeletonLineShort} aria-hidden="true" />
                : <span>{displayedStore || "Магазин не указан"}</span>}
            </div>
            <div className={styles.productStatus}>
              {!product && availability === null ? <div className={styles.skeletonLineShort} aria-hidden="true" /> : <div className={styles.availability}>
                {availability === true && <span className={styles.availabilityDot} />}
                <span>{availability === true ? "В наличии" : availability === false ? "Нет в наличии" : "Наличие не указано"}</span>
              </div>}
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

            <div className={styles.section} role="region" aria-label="Наличие и цены">
              <div className={styles.sectionTitle} role="heading" aria-level={2}>Наличие и цены</div>
              {product ? (
                <div className={styles.coverage}>
                  {product.checked_locations === 0 && product.total_locations > 0
                    ? "Данные устарели. Нажмите «Обновить»."
                    : `Актуальные данные по ${product.checked_locations} из ${product.total_locations} точек`}
                </div>
              ) : (
                <div className={styles.skeletonLineShort} aria-hidden="true" />
              )}
              {displayedOffers.map((offer) => (
                <div className={styles.offer} key={offer.location_id}>
                  <div className={styles.offerDetails}>
                    <div className={styles.offerAddress}>{offer.address}</div>
                    {offer.in_stock === true && offer.current_price !== null && (
                      <div className={`${styles.offerPrices} ${styles.copyable}`}>
                        <span className={styles.offerCurrentPrice}>{formatPrice(offer.current_price)}</span>
                        {offer.previous_price !== null && offer.previous_price > offer.current_price && (
                          <span className={styles.offerOldPrice}>{formatPrice(offer.previous_price)}</span>
                        )}
                        {offer.discount_percent !== null && offer.discount_percent > 0 && (
                          <span className={styles.offerDiscount}>−{new Intl.NumberFormat("ru-RU").format(offer.discount_percent)}%</span>
                        )}
                      </div>
                    )}
                  </div>
                  <div className={styles.offerMeta}>
                    <span className={styles.offerStock} data-available={offer.in_stock === true}>
                      {offer.in_stock === true && <span className={styles.availabilityDot} />}
                    {offer.in_stock === true ? "В наличии" : offer.in_stock === false ? "Нет в наличии" : "Наличие не указано"}
                    </span>
                    {offer.last_checked && (
                      <time className={styles.offerUpdated} dateTime={offer.last_checked}>
                        {formatRelativeTime(offer.last_checked)}
                      </time>
                    )}
                  </div>
                </div>
              ))}
              {Array.from({ length: refreshingOffers ? offersRemaining : product ? 0 : 1 }, (_, index) => (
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
              {refreshingOffers ? (
                <span className={styles.refreshProgress} role="status">Проверяем адреса…</span>
              ) : product && (offersRemaining > 0 || retryAvailable) && (
                <button className={styles.textAction} type="button" onClick={refreshOffers}>
                  {product.checked_locations === 0 ? "Обновить" : retryAvailable ? "Повторить" : "Показать все"}
                </button>
              )}
            </div>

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
