import { useEffect, useState } from "react"
import logo from "../../assets/logo.svg"
import { useToast } from "../../components/Toast/ToastProvider"
import { loadCatalog } from "./catalog.api"
import type { Product, Store } from "./catalog.api"
import styles from "./CatalogPage.module.css"

const priceFormatter = new Intl.NumberFormat("ru-RU", {
  maximumFractionDigits: 2
})

export default function CatalogPage() {
  const [products, setProducts] = useState<Product[]>([])
  const [stores, setStores] = useState<Store[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState(false)
  const [retryKey, setRetryKey] = useState(0)
  const { showToast } = useToast()

  useEffect(() => {
    let isCurrent = true

    setIsLoading(true)
    setError(false)

    loadCatalog()
      .then((catalog) => {
        if (isCurrent) {
          setProducts(catalog.products)
          setStores(catalog.stores)
        }
      })
      .catch(() => {
        if (isCurrent) {
          setError(true)
          if (retryKey > 0) showToast({ message: "Не удалось загрузить товары", type: "error" })
        }
      })
      .finally(() => {
        if (isCurrent) setIsLoading(false)
      })

    return () => {
      isCurrent = false
    }
  }, [retryKey, showToast])

  const storeNames = new Map(stores.map((store) => [store.id, store.name]))
  const showCenteredState = !isLoading && (error || products.length === 0)

  return (
    <div className={showCenteredState ? `${styles.page} ${styles.centered}` : styles.page}>
      <div className={styles.heading}>
        <header className={styles.header}>
          <img className={styles.logo} src={logo} alt="" />
          <div className="page-title" role="heading" aria-level={1}>Продукты Даром</div>
        </header>
        <div className={styles.sectionTitle} id="catalog-title" role="heading" aria-level={2}>
          Каталог
        </div>
      </div>

      <section aria-labelledby="catalog-title">
        {isLoading && (
          <>
            <p className={styles.loadingStatus} role="status">Загружаем товары…</p>
            {/* Карточки скелетона скрыты от скринридера: состояние уже озвучивает role=status. */}
            <div className={styles.grid} aria-hidden="true">
              {Array.from({ length: 8 }, (_, index) => (
                <article className={styles.card} key={index}>
                  <div className={`${styles.imageFrame} ${styles.skeletonImage}`} />
                  <div className={styles.details}>
                    <div className={`${styles.skeletonLine} ${styles.skeletonName}`} />
                    <div className={`${styles.skeletonLine} ${styles.skeletonPrice}`} />
                    <div className={`${styles.skeletonLine} ${styles.skeletonStore}`} />
                  </div>
                </article>
              ))}
            </div>
          </>
        )}

        {!isLoading && error && (
          <div className={styles.state}>
            <p className={styles.message} role="alert">
              Не удалось загрузить товары. Проверьте подключение и попробуйте ещё раз.
            </p>
            <button className={styles.retryButton} type="button" onClick={() => setRetryKey((key) => key + 1)}>
              Попробовать снова
            </button>
          </div>
        )}

        {!isLoading && !error && products.length === 0 && (
          <div className={styles.state}>
            <p className={styles.message}>В каталоге пока нет товаров</p>
          </div>
        )}

        {!isLoading && !error && products.length > 0 && (
          <div className={styles.grid}>
            {products.map((product) => {
              const price = product.current_price
              const previousPrice = product.previous_price
              const discount = product.discount_percent
              const hasDiscount = discount !== null && discount > 0

              return (
                <article className={styles.card} key={product.id}>
                  <div className={styles.imageFrame}>
                    {product.image_url && (
                      <img
                        key={product.image_url}
                        className={styles.productImage}
                        src={product.image_url}
                        alt={product.name}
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
                      {hasDiscount && <span className={styles.discount}>−{priceFormatter.format(discount)}%</span>}
                    </div>
                    <div className={styles.store}>{storeNames.get(product.store_id) ?? "Магазин"}</div>
                    {product.in_stock === false && <div className={styles.availability}>Нет в наличии</div>}
                    {product.price_location_address && (
                      <div className={styles.address}>{product.price_location_address}</div>
                    )}
                  </div>
                </article>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}
