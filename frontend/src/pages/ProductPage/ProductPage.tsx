import { useIsPresent } from "framer-motion"
import { useEffect, useState } from "react"
import { useLocation, useNavigate, useParams } from "react-router-dom"
import autorenewIcon from "../../assets/icons/autorenew.svg"
import ChevronDownIcon from "../../assets/icons/chevron-down.svg?react"
import magnitLogo from "../../assets/magnit.svg"
import TelegramBackButtonController from "../../components/TelegramBackButton/TelegramBackButtonController"
import { useTrackingState } from "../../features/tracking/TrackingState"
import { ApiError } from "../../services/api"
import { getTelegramBackButton } from "../../services/helpers"
import { fetchCategories, fetchStores } from "../CatalogPage/catalog.api"
import TrackingEditor, { type TrackingTarget } from "../TrackingPage/TrackingEditor"
import { fetchProduct, type ProductDetail } from "./product.api"
import styles from "./ProductPage.module.css"

type LocationState = { returnTo?: string }

const relativeTime = new Intl.RelativeTimeFormat("ru-RU", { numeric: "always" })

function formatPrice(price: number | null) {
  return price === null ? "Нет данных о цене" : `${new Intl.NumberFormat("ru-RU").format(price)} ₽`
}

function formatUpdatedAt(value: string | null) {
  if (!value) return "Время проверки неизвестно"
  const timestamp = Date.parse(value)
  if (Number.isNaN(timestamp)) return "Время проверки неизвестно"

  const minutes = Math.floor((Date.now() - timestamp) / 60_000)
  if (minutes < 1) return "Обновлено только что"
  if (minutes < 60) return `Обновлено ${relativeTime.format(-minutes, "minute")}`

  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `Обновлено ${relativeTime.format(-hours, "hour")}`
  return `Обновлено ${relativeTime.format(-Math.floor(hours / 24), "day")}`
}

function isSafeReturnPath(path: string | undefined) {
  return path === "/" || path === "/tracking" || path === "/profile"
}

export default function ProductPage() {
  const { productId = "" } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const isPresent = useIsPresent()
  const hasTelegramBackButton = Boolean(getTelegramBackButton())
  const { trackedProductIds, productRules, isLoading: trackingLoading } = useTrackingState()
  const [product, setProduct] = useState<ProductDetail | null>(null)
  const [storeName, setStoreName] = useState("")
  const [categoryName, setCategoryName] = useState("")
  const [status, setStatus] = useState<"loading" | "ready" | "not-found" | "error">("loading")
  const [trackOpen, setTrackOpen] = useState(false)
  const returnTo = (location.state as LocationState | null)?.returnTo
  const isTracked = product !== null && trackedProductIds.has(product.id)
  const hasDiscount = (product?.discount_percent ?? 0) > 0

  useEffect(function loadProduct() {
    const controller = new AbortController()
    let active = true
    setStatus("loading")
    setProduct(null)

    async function loadRelatedProductInfo(item: ProductDetail) {
      const [storesResult, categoriesResult] = await Promise.allSettled([
        fetchStores(controller.signal),
        fetchCategories([item.store_id], controller.signal)
      ])
      if (!active) return
      setProduct(item)
      const stores = storesResult.status === "fulfilled" ? storesResult.value : []
      const categories = categoriesResult.status === "fulfilled" ? categoriesResult.value : []
      setStoreName(stores.find((store) => store.id === item.store_id)?.name ?? "")
      setCategoryName(categories.find((category) => category.id === item.category_id)?.name ?? "")
      setStatus("ready")
    }

    void fetchProduct(productId, controller.signal)
      .then(loadRelatedProductInfo)
      .catch(function handleProductLoadError(error: unknown) {
        if (!active || controller.signal.aborted) return
        setStatus(error instanceof ApiError && error.status === 404 ? "not-found" : "error")
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [productId])

  // Переход из списка закрывает карточку по истории, прямой вход ведёт в каталог.
  function goBack() {
    if (isSafeReturnPath(returnTo)) navigate(-1)
    else navigate("/", { replace: true })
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
        {!hasTelegramBackButton && (
          <button className={styles.back} type="button" onClick={goBack} aria-label="Назад">
            <ChevronDownIcon aria-hidden="true" />
          </button>
        )}
        <div className={styles.headerTitle} role="heading" aria-level={1} tabIndex={-1}>Товар</div>
      </header>
      <div className={styles.scrollArea}>
        {status === "loading" && (
          <div className={styles.skeleton} aria-label="Загружаем товар">
            <div className={styles.skeletonImage} />
            <div className={styles.skeletonLine} />
            <div className={styles.skeletonLineShort} />
          </div>
        )}
        {status === "not-found" && <p className={styles.message}>Товар не найден</p>}
        {status === "error" && <p className={styles.message}>Не удалось загрузить товар. Попробуйте вернуться и открыть его снова.</p>}

        {status === "ready" && product && (
          <div className={styles.content}>
            <div className={styles.imageFrame}>
              {product.image_url && <img className={styles.image} src={product.image_url} alt={product.name} />}
            </div>
            <div className={styles.titleBlock}>
              <div className={styles.name} role="heading" aria-level={2}>{product.name}</div>
              <div className={styles.prices}>
                <strong className={hasDiscount ? `${styles.currentPrice} ${styles.salePrice}` : styles.currentPrice}>{formatPrice(product.current_price)}</strong>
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
              <section className={styles.section}>
                <div className={styles.sectionTitle} role="heading" aria-level={2}>Описание</div>
                <p className={styles.description}>{product.description}</p>
              </section>
            )}
            <button
              className={isTracked ? `${styles.trackButton} ${styles.tracked}` : styles.trackButton}
              type="button"
              disabled={trackingLoading}
              onClick={() => setTrackOpen(true)}
            >
              {isTracked ? "Отслеживается" : "Отслеживать"}
            </button>

            <section className={styles.section}>
              <div className={styles.sectionTitle} role="heading" aria-level={2}>Наличие и цены</div>
              <p className={styles.coverage}>Проверены {product.checked_locations} из {product.total_locations} точек</p>
              {product.offers.length > 0 ? product.offers.map((offer) => (
                <div className={styles.offer} key={offer.location_id}>
                  <div className={styles.offerDetails}>
                    <div className={styles.offerAddress}>{offer.address}</div>
                    <div className={styles.offerPrice}>{formatPrice(offer.current_price)}</div>
                  </div>
                  <span className={styles.offerStock} data-available={offer.in_stock === true}>
                    {offer.in_stock === true && <span className={styles.availabilityDot} />}
                    {offer.in_stock === true ? "В наличии" : offer.in_stock === false ? "Нет в наличии" : "Наличие не указано"}
                  </span>
                </div>
              )) : <p className={styles.noOffers}>Пока нет данных по точкам. Для остальных адресов наличие неизвестно.</p>}
            </section>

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
