import { useIsPresent } from "framer-motion"
import { useEffect, useRef, useState } from "react"
import { useLocation, useNavigate, useParams } from "react-router-dom"
import autorenewIcon from "../../assets/icons/autorenew.svg"
import ChevronDownIcon from "../../assets/icons/chevron-down.svg?react"
import magnitLogo from "../../assets/magnit.svg"
import TelegramBackButtonController from "../../components/TelegramBackButton/TelegramBackButtonController"
import { useTrackingState } from "../../contexts/TrackingContext"
import { useToast } from "../../contexts/ToastContext"
import { ApiError } from "../../services/api"
import { formatRelativeTime } from "../../services/relativeTime"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"
import { fetchCategories, fetchStores } from "../CatalogPage/catalog.api"
import TrackingEditor, { type TrackingTarget } from "../TrackingPage/TrackingEditor"
import { fetchProduct, fetchProductOfferRefresh, type ProductDetail } from "./product.api"
import styles from "./ProductPage.module.css"

type LocationState = { returnTo?: string }

// Форматирует цену товара для карточки.
function formatPrice(price: number | null) {
  return price === null ? "Нет данных о цене" : `${new Intl.NumberFormat("ru-RU").format(price)} ₽`
}

// Показывает время последней проверки относительно текущего момента.
function formatUpdatedAt(value: string | null) {
  const age = value ? formatRelativeTime(value) : ""
  return age ? `Обновлено ${age}` : "Время проверки неизвестно"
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
  const returnTo = (location.state as LocationState | null)?.returnTo
  const isTracked = product !== null && trackedProductIds.has(product.id)
  const hasDiscount = (product?.discount_percent ?? 0) > 0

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
    setRefreshingOffers(false)
    setOffersRemaining(0)
    setRetryAvailable(false)

    // Дополняет карточку названиями магазина и категории.
    async function loadRelatedProductInfo(item: ProductDetail) {
      const [storesResult, categoriesResult] = await Promise.allSettled([
        fetchStores(),
        fetchCategories([item.store_id])
      ])
      if (!active) return
      setProduct(item)
      setOffersRemaining(Math.max(0, item.total_locations - item.checked_locations))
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
        if (active) await loadRelatedProductInfo(item)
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
  }, [productId])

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
  const targets: TrackingTarget[] = product
    ? [{ type: "product", id: product.id, name: product.name, storeName, imageUrl: product.image_url }]
    : []
  if (product?.category_id && categoryName) {
    targets.push({ type: "category", id: product.category_id, name: categoryName, storeName })
  }

  return (
    <main className={styles.sheet}>
      {isPresent && !trackOpen && <TelegramBackButtonController onBack={goBack} />}
      <header className={styles.header}>
        <button className={styles.back} type="button" onClick={goBack} aria-label="Назад">
          <ChevronDownIcon aria-hidden="true" />
        </button>
        <div className={styles.headerTitle} role="heading" aria-level={1}>Товар</div>
      </header>
      <div className={styles.scrollArea}>
        {status === "loading" && showLoading && (
          <div className={styles.skeleton} aria-label="Загружаем товар">
            <div className={styles.skeletonImage} />
            <div className={styles.skeletonLine} />
            <div className={styles.skeletonLineShort} />
          </div>
        )}
        {status === "not-found" && <div className={styles.message}>Товар не найден</div>}
        {status === "error" && <div className={styles.message}>Не удалось загрузить товар. Попробуйте вернуться и открыть его снова.</div>}

        {status === "ready" && product && (
          <div className={styles.content}>
            <div className={styles.imageFrame}>
              {product.image_url && <img className={styles.image} src={product.image_url} alt={product.name} />}
            </div>
            <div className={styles.titleBlock}>
              <div className={`${styles.name} ${styles.copyable}`} role="heading" aria-level={2}>{product.name}</div>
              <div className={`${styles.prices} ${styles.copyable}`}>
                <span className={hasDiscount ? `${styles.currentPrice} ${styles.salePrice}` : styles.currentPrice}>{formatPrice(product.current_price)}</span>
                {product.previous_price !== null && product.previous_price > (product.current_price ?? 0) && (
                  <span className={styles.oldPrice}>{formatPrice(product.previous_price)}</span>
                )}
                {product.discount_percent !== null && product.discount_percent > 0 && (
                  <span className={styles.discount}>−{new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(product.discount_percent)}%</span>
                )}
              </div>
            </div>

            <div className={styles.storeLine}>
              {storeName && /магнит/i.test(storeName) && <img className={styles.storeLogo} src={magnitLogo} alt="" />}
              <span>{storeName || "Магазин не указан"}</span>
            </div>
            <div className={styles.productStatus}>
              <div className={styles.availability}>
                {product.in_stock === true && <span className={styles.availabilityDot} />}
                <span>{product.in_stock === true ? "В наличии" : product.in_stock === false ? "Нет в наличии" : "Наличие не указано"}</span>
              </div>
              <div className={styles.checked}>
                <img className={styles.refreshIcon} src={autorenewIcon} alt="" />
                <span>{formatUpdatedAt(product.last_checked)}</span>
              </div>
            </div>
            <div className={styles.category}>Категория: {categoryName || "Не указана"}</div>
            {product.description && (
              <div className={styles.section}>
                <div className={styles.sectionTitle} role="heading" aria-level={2}>Описание</div>
                <div className={`${styles.description} ${styles.copyable}`}>{product.description}</div>
              </div>
            )}
            <button
              className={isTracked ? `${styles.trackButton} ${styles.tracked}` : styles.trackButton}
              type="button"
              disabled={trackingLoading}
              onClick={() => setTrackOpen(true)}
            >
              {isTracked ? "Отслеживается" : "Отслеживать"}
            </button>

            <div className={styles.section} role="region" aria-label="Наличие и цены">
              <div className={styles.sectionTitle} role="heading" aria-level={2}>Наличие и цены</div>
              <div className={styles.coverage}>Актуальные данные по {product.checked_locations} из {product.total_locations} точек</div>
              {refreshingOffers ? (
                <span className={styles.refreshProgress} role="status">Проверяем адреса…</span>
              ) : (offersRemaining > 0 || retryAvailable) && (
                <button className={styles.textAction} type="button" onClick={refreshOffers}>
                  {retryAvailable ? "Повторить" : "Показать все"}
                </button>
              )}
              {product.offers.map((offer) => (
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
                      {offer.in_stock === true ? "В наличии" : "Нет в наличии"}
                    </span>
                    {offer.last_checked && (
                      <time className={styles.offerUpdated} dateTime={offer.last_checked}>
                        {formatRelativeTime(offer.last_checked)}
                      </time>
                    )}
                  </div>
                </div>
              ))}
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
