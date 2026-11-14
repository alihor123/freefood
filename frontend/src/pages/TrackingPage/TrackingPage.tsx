import { useState } from "react"
import { useLocation, useNavigate } from "react-router-dom"
import ChevronRightIcon from "../../assets/icons/chevron-right.svg?react"
import PageHeader from "../../components/PageHeader/PageHeader"
import { useTrackingState } from "../../contexts/TrackingContext"
import TrackingEditor, { type TrackingTarget } from "./TrackingEditor"
import type { TrackingRule } from "./tracking.api"
import styles from "./TrackingPage.module.css"
import { categoryIcons } from "../../services/categoryIcons"
import { useDelayedLoading } from "../../hooks/useDelayedLoading"

// Показывает список правил отслеживания и позволяет менять их состояние.
export default function TrackingPage() {
  const { rules, isLoading, hasError, updatingRuleIds, toggleRule } = useTrackingState()
  const showLoading = useDelayedLoading(isLoading)
  const [editingRule, setEditingRule] = useState<TrackingRule | undefined>()
  const [isEditorOpen, setIsEditorOpen] = useState(false)
  // Сохраняет выбранную вкладку при открытии карточки товара.
  const [activeTab, setActiveTab] = useState<"products" | "categories">("products")
  const location = useLocation()
  const navigate = useNavigate()
  // Рендерит одну вкладку со своим независимым состоянием прокрутки.
  function renderTab(tab: "products" | "categories") {
    const tabRules = rules.filter((rule) => tab === "products" ? rule.product_id !== null : rule.product_id === null)
    const isActive = activeTab === tab
    return (
      <div className={isActive ? styles.activePane : styles.inactivePane} role="tabpanel" aria-hidden={!isActive} inert={!isActive} key={tab}>
        {isLoading && rules.length === 0 ? showLoading ? (
          <div className={styles.list} role="region" aria-label="Загрузка отслеживаний" aria-busy="true">
            {Array.from({ length: 4 }, (_, index) => <div className={styles.skeleton} key={index} />)}
          </div>
        ) : null : hasError && rules.length === 0 ? (
          <div className={styles.state}><div className={styles.stateTitle}>Не удалось загрузить список</div></div>
        ) : tabRules.length === 0 ? (
          <div className={styles.state}>
            <div className={styles.stateTitle}>{tab === "products" ? "Пока нет отслеживаемых товаров" : "Пока нет отслеживаемых категорий"}</div>
            <div className={styles.stateText}>Добавьте товар или категорию из каталога, чтобы следить за скидками.</div>
          </div>
        ) : (
          <div className={styles.list} role="region" aria-label="Список отслеживаний">
            {tabRules.map((rule) => {
              const product = rule.product
              const category = rule.category
              const isProduct = rule.product_id !== null
              const updating = updatingRuleIds.has(rule.id)
              const CategoryIcon = !isProduct && category?.name ? categoryIcons[category.name] : undefined
              return (
                <div className={`${styles.card} ${!isProduct ? styles.categoryCard : ""}`} key={rule.id}>
                  {product?.image_url ? <img className={styles.image} src={product.image_url} alt="" /> : CategoryIcon && <CategoryIcon className={`${styles.image} ${styles.categoryImage}`} aria-hidden="true" />}
                  <button className={styles.cardContent} type="button" disabled={updating} onClick={() => edit(rule)}>
                    <span className={styles.targetName}>{product?.name ?? (isProduct ? "Товар" : category?.name ?? "Категория")}</span>
                    <span className={styles.targetMeta}>{isProduct ? "Товар" : "Категория"} · скидка от {rule.min_discount_percent}%</span>
                  </button>
                  <button className={styles.editButton} type="button" disabled={updating} aria-label={`Изменить отслеживание: ${product?.name ?? category?.name ?? "Категория"}`} onClick={() => edit(rule)}>
                    <ChevronRightIcon className={styles.chevron} aria-hidden="true" />
                  </button>
                  <label className={styles.switch}>
                    <span className={styles.srOnly}>Отслеживание включено</span>
                    <input type="checkbox" checked={rule.is_active} disabled={updating} onChange={() => void toggleRule(rule)} />
                    <span className={styles.switchTrack} aria-hidden="true" />
                  </label>
                </div>
              )
            })}
          </div>
        )}
      </div>
    )
  }

  // Открывает редактор выбранного правила.
  function edit(rule: TrackingRule) {
    setEditingRule(rule)
    setIsEditorOpen(true)
  }

  const editorTarget: TrackingTarget[] = editingRule
    ? [editingRule.product_id !== null
      ? {
        type: "product",
        id: editingRule.product_id,
        name: editingRule.product?.name ?? "Товар",
        imageUrl: editingRule.product?.image_url
      }
      : {
        type: "category",
        id: editingRule.category_id ?? 0,
        name: editingRule.category?.name ?? "Категория"
      }]
    : []

  return (
    <div className={styles.page}>
      <PageHeader title="Мои отслеживания" />

      <div className={styles.tabs} role="tablist" aria-label="Тип отслеживаний">
        <button className={activeTab === "products" ? styles.activeTab : styles.tab} role="tab" aria-selected={activeTab === "products"} type="button" onClick={() => setActiveTab("products")}>Товары</button>
        <button className={activeTab === "categories" ? styles.activeTab : styles.tab} role="tab" aria-selected={activeTab === "categories"} type="button" onClick={() => setActiveTab("categories")}>Категории</button>
      </div>
      <div className={styles.body}>{renderTab("products")}{renderTab("categories")}</div>

      <TrackingEditor
        open={isEditorOpen}
        onOpenChange={(open) => {
          setIsEditorOpen(open)
          if (!open) setEditingRule(undefined)
        }}
        targets={editorTarget}
        rule={editingRule}
        onOpenProduct={(productId) => {
          setIsEditorOpen(false)
          setEditingRule(undefined)
          navigate(`/products/${productId}`, { state: { backgroundLocation: location, returnTo: "/tracking" } })
        }}
      />
    </div>
  )
}
