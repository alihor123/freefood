import { useState } from "react"
import { Link } from "react-router-dom"
import { useAuth } from "../../contexts/AuthContext"
import { useToast } from "../../contexts/ToastContext"
import ChevronRightIcon from "../../assets/icons/chevron-right.svg?react"
import PageHeader from "../../components/PageHeader/PageHeader"
import { useTrackingState } from "../../contexts/TrackingContext"
import TrackingEditor, { type TrackingTarget } from "./TrackingEditor"
import { updateTracking, type TrackingRule } from "./tracking.api"
import styles from "./TrackingPage.module.css"
import { categoryIcons } from "../../services/categoryIcons"

// Показывает список правил отслеживания и позволяет менять их состояние.
export default function TrackingPage() {
  const { status } = useAuth()
  const { rules, isLoading, hasError, applyRule } = useTrackingState()
  const [editingRule, setEditingRule] = useState<TrackingRule | undefined>()
  const [isEditorOpen, setIsEditorOpen] = useState(false)
  const [updatingRuleIds, setUpdatingRuleIds] = useState<Set<number>>(() => new Set())
  const { showToast } = useToast()

  // Включает или отключает правило и обновляет общий список.
  async function toggleRule(rule: TrackingRule) {
    if (updatingRuleIds.has(rule.id)) return
    const nextState = !rule.is_active
    setUpdatingRuleIds((current) => new Set(current).add(rule.id))
    try {
      const updatedRule = await updateTracking(rule.id, { is_active: nextState })
      applyRule(updatedRule)
    } catch (error) {
      showToast({ message: error instanceof Error ? error.message : "Не удалось изменить отслеживание", type: "error" })
    } finally {
      setUpdatingRuleIds((current) => {
        const next = new Set(current)
        next.delete(rule.id)
        return next
      })
    }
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

      {status === "guest" ? (
        <div className={styles.state}>
          <div className={styles.stateTitle}>Войдите, чтобы сохранять отслеживания</div>
          <div className={styles.stateText}>Авторизуйтесь через Telegram, чтобы получать уведомления о скидках на выбранные товары и категории.</div>
          <Link className={styles.primaryButton} to="/profile">Открыть профиль</Link>
        </div>
      ) : isLoading && rules.length === 0 ? (
        <div className={styles.list} role="region" aria-label="Загрузка отслеживаний" aria-busy="true">
          {Array.from({ length: 4 }, (_, index) => <div className={styles.skeleton} key={index} />)}
        </div>
      ) : hasError && rules.length === 0 ? (
        <div className={styles.state}>
          <div className={styles.stateTitle}>Не удалось загрузить список</div>
        </div>
      ) : rules.length === 0 ? (
        <div className={styles.state}>
          <div className={styles.stateTitle}>Пока нет отслеживаний</div>
          <div className={styles.stateText}>Добавьте товар или категорию из каталога, чтобы следить за скидками.</div>
        </div>
      ) : (
        <div className={styles.list} role="region" aria-label="Список отслеживаний">
          {rules.map((rule) => {
            const product = rule.product
            const category = rule.category
            const isProduct = rule.product_id !== null
            const categoryIcon = !isProduct && category?.name ? categoryIcons[category.name] : undefined
            return (
              <div className={styles.card} key={rule.id}>
                {product?.image_url ? <img className={styles.image} src={product.image_url} alt="" /> : categoryIcon && <img className={`${styles.image} ${styles.categoryImage}`} src={categoryIcon} alt="" />}
                <button className={styles.cardContent} type="button" onClick={() => edit(rule)}>
                  <span className={styles.targetName}>{product?.name ?? (isProduct ? "Товар" : category?.name ?? "Категория")}</span>
                  <span className={styles.targetMeta}>{isProduct ? "Товар" : "Категория"} · скидка от {rule.min_discount_percent}%</span>
                </button>
                <button className={styles.editButton} type="button" aria-label={`Изменить отслеживание: ${product?.name ?? category?.name ?? "Категория"}`} onClick={() => edit(rule)}>
                  <ChevronRightIcon className={styles.chevron} aria-hidden="true" />
                </button>
                <label className={styles.switch}>
                  <span className={styles.srOnly}>Отслеживание включено</span>
                  <input type="checkbox" checked={rule.is_active} disabled={updatingRuleIds.has(rule.id)} onChange={() => void toggleRule(rule)} />
                  <span className={styles.switchTrack} aria-hidden="true" />
                </label>
              </div>
            )
          })}
        </div>
      )}

      <TrackingEditor
        open={isEditorOpen}
        onOpenChange={(open) => {
          setIsEditorOpen(open)
          if (!open) setEditingRule(undefined)
        }}
        targets={editorTarget}
        rule={editingRule}
      />
    </div>
  )
}
