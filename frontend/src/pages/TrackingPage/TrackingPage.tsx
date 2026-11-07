import { useCallback, useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { ApiError } from "../../services/api"
import { useAuth } from "../../features/auth/AuthProvider"
import { useToast } from "../../components/Toast/ToastProvider"
import NotificationsButton from "../../components/Notifications/NotificationsButton"
import TrackingEditor, { type TrackingTarget } from "./TrackingEditor"
import { loadTracking, updateTracking, type TrackingRule } from "./tracking.api"
import styles from "./TrackingPage.module.css"

export default function TrackingPage() {
  const { status } = useAuth()
  const [rules, setRules] = useState<TrackingRule[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [hasError, setHasError] = useState(false)
  const [editingRule, setEditingRule] = useState<TrackingRule | undefined>()
  const [isEditorOpen, setIsEditorOpen] = useState(false)
  const [updatingRuleIds, setUpdatingRuleIds] = useState<Set<number>>(() => new Set())
  const refreshRequest = useRef<Promise<void> | null>(null)
  const { showToast } = useToast()

  const refresh = useCallback(() => {
    if (refreshRequest.current) return refreshRequest.current

    setIsLoading(true)
    setHasError(false)
    const request = loadTracking()
      .then((result) => setRules(result.items))
      .catch((error: unknown) => {
        setHasError(true)
        showToast({
          message: error instanceof ApiError ? error.message : "Не удалось загрузить отслеживания",
          type: "error"
        })
      })
      .finally(() => {
        setIsLoading(false)
        refreshRequest.current = null
      })
    refreshRequest.current = request
    return request
  }, [showToast])

  useEffect(() => {
    if (status === "authenticated") void refresh()
    else setIsLoading(false)
  }, [refresh, status])

  const toggleRule = async (rule: TrackingRule) => {
    if (updatingRuleIds.has(rule.id)) return
    const nextState = !rule.is_active
    setUpdatingRuleIds((current) => new Set(current).add(rule.id))
    setRules((current) => current.map((item) => item.id === rule.id ? { ...item, is_active: nextState } : item))
    try {
      await updateTracking(rule.id, { is_active: nextState })
    } catch (error) {
      setRules((current) => current.map((item) => item.id === rule.id ? { ...item, is_active: rule.is_active } : item))
      showToast({ message: error instanceof Error ? error.message : "Не удалось изменить отслеживание", type: "error" })
    } finally {
      setUpdatingRuleIds((current) => {
        const next = new Set(current)
        next.delete(rule.id)
        return next
      })
    }
  }

  const edit = (rule: TrackingRule) => {
    setEditingRule(rule)
    setIsEditorOpen(true)
  }

  const editorTarget: TrackingTarget[] = editingRule
    ? [editingRule.product
      ? { type: "product", id: editingRule.product.id, name: editingRule.product.name, imageUrl: editingRule.product.image_url }
      : { type: "category", id: editingRule.category?.id ?? editingRule.category_id ?? 0, name: editingRule.category?.name ?? "Категория" }]
    : []

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div className={styles.heading} role="heading" aria-level={1}>Мои отслеживания</div>
        <NotificationsButton />
      </header>

      {status === "guest" ? (
        <section className={styles.state}>
          <div className={styles.stateTitle}>Войдите, чтобы сохранять отслеживания</div>
          <p className={styles.stateText}>Авторизуйтесь через Telegram, чтобы получать уведомления о скидках на выбранные товары и категории.</p>
          <Link className={styles.primaryButton} to="/profile">Открыть профиль</Link>
        </section>
      ) : isLoading && rules.length === 0 ? (
        <section className={styles.list} aria-label="Загрузка отслеживаний" aria-busy="true">
          {Array.from({ length: 4 }, (_, index) => <div className={styles.skeleton} key={index} />)}
        </section>
      ) : hasError && rules.length === 0 ? (
        <section className={styles.state}>
          <div className={styles.stateTitle}>Не удалось загрузить список</div>
        </section>
      ) : rules.length === 0 ? (
        <section className={styles.state}>
          <div className={styles.stateTitle}>Пока нет отслеживаний</div>
          <p className={styles.stateText}>Добавьте товар или категорию из каталога, чтобы следить за скидками.</p>
          <Link className={styles.primaryButton} to="/">Перейти в каталог</Link>
        </section>
      ) : (
        <section className={styles.list} aria-label="Список отслеживаний">
          {rules.map((rule) => {
            const product = rule.product
            const category = rule.category
            return (
              <article className={styles.card} key={rule.id}>
                {product?.image_url && <img className={styles.image} src={product.image_url} alt="" />}
                <button className={styles.cardContent} type="button" onClick={() => edit(rule)}>
                  <span className={styles.targetName}>{product?.name ?? category?.name ?? "Отслеживание"}</span>
                  <span className={styles.targetMeta}>{product ? "Товар" : "Категория"} · скидка от {rule.min_discount_percent}%</span>
                </button>
                <label className={styles.switch}>
                  <span className={styles.srOnly}>Отслеживание включено</span>
                  <input type="checkbox" checked={rule.is_active} disabled={updatingRuleIds.has(rule.id)} onChange={() => void toggleRule(rule)} />
                  <span className={styles.switchTrack} aria-hidden="true" />
                </label>
              </article>
            )
          })}
        </section>
      )}

      <TrackingEditor
        open={isEditorOpen}
        onOpenChange={(open) => {
          setIsEditorOpen(open)
          if (!open) setEditingRule(undefined)
        }}
        targets={editorTarget}
        rule={editingRule}
        onSaved={() => void refresh()}
      />
    </div>
  )
}
