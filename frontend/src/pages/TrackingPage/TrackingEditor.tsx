import { useEffect, useState } from "react"
import { Radio, RadioGroup } from "react-aria-components"
import { ApiError } from "../../services/api"
import { categoryIcons } from "../../services/categoryIcons"
import { useToast } from "../../contexts/ToastContext"
import BottomSheet from "../../components/BottomSheet/BottomSheet"
import DiscountSlider from "../../components/DiscountSlider/DiscountSlider"
import RadioIndicator from "../../components/RadioIndicator/RadioIndicator"
import { useAuth } from "../../contexts/AuthContext"
import { useTrackingState } from "../../contexts/TrackingContext"
import { createTracking, deleteTracking, updateTracking, type TrackingRule } from "./tracking.api"
import styles from "./TrackingPage.module.css"
import MagnitLogo from "../../assets/magnit.svg?react"

export type TrackingTarget = {
  type: "product" | "category"
  id: number
  name: string
  storeName?: string
  imageUrl?: string | null
}

type TrackingEditorProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  targets: TrackingTarget[]
  rule?: TrackingRule
  reactivateOnSave?: boolean
}

// Настраивает, сохраняет или удаляет правило отслеживания.
export default function TrackingEditor({ open, onOpenChange, targets, rule, reactivateOnSave = false }: TrackingEditorProps) {
  const [selectedIndex, setSelectedIndex] = useState(0)
  const [threshold, setThreshold] = useState(rule?.min_discount_percent ?? 10)
  const [isSaving, setIsSaving] = useState(false)
  const { showToast } = useToast()
  const { user } = useAuth()
  const { applyRule, removeRule, updatingRuleIds } = useTrackingState()
  const isUpdating = isSaving || (rule !== undefined && updatingRuleIds.has(rule.id))

  // Заполняет форму при открытии по текущему правилу или значениям по умолчанию.
  useEffect(function resetTrackingFormOnOpen() {
    if (open) {
      setSelectedIndex(0)
      setThreshold(rule?.min_discount_percent ?? 10)
    }
  }, [open, rule])

  // Сохраняет новое правило или обновлённые настройки.
  async function save() {
    const target = targets[selectedIndex]
    if (!target || isUpdating) return
    setIsSaving(true)
    try {
      const savedRule = rule
        ? await updateTracking(rule.id, {
          min_discount_percent: threshold,
          ...(reactivateOnSave ? { is_active: true } : {})
        })
        : await createTracking(target, threshold)
      applyRule(savedRule)
      showToast({ message: rule ? "Настройки отслеживания сохранены" : "Отслеживание добавлено", type: "success" })
      onOpenChange(false)
    } catch (error) {
      showToast({
        message: error instanceof ApiError && error.status === 409
          ? "Это отслеживание уже есть в списке"
          : error instanceof Error ? error.message : "Не удалось сохранить отслеживание",
        type: "error"
      })
    } finally {
      setIsSaving(false)
    }
  }

  // Удаляет текущее правило отслеживания.
  async function remove() {
    if (!rule || isUpdating) return
    setIsSaving(true)
    try {
      await deleteTracking(rule.id)
      removeRule(rule.id)
      showToast({ message: "Отслеживание удалено", type: "success" })
      onOpenChange(false)
    } catch (error) {
      showToast({ message: error instanceof Error ? error.message : "Не удалось удалить отслеживание", type: "error" })
    } finally {
      setIsSaving(false)
    }
  }

  const previewTarget = targets.find((target) => target.type === "product") ?? targets[0]
  const isCategoryPreview = previewTarget?.type === "category"
  const CategoryIcon = isCategoryPreview ? categoryIcons[previewTarget.name] : undefined
  const previewImage = isCategoryPreview ? undefined : previewTarget?.imageUrl
  const title = "Отслеживание"
  if (!user) {
    return <BottomSheet open={open} onOpenChange={onOpenChange} title={title}>
      <div className={styles.editor}>Откройте приложение через Telegram, чтобы отслеживать скидки</div>
    </BottomSheet>
  }

  return (
    <BottomSheet open={open} onOpenChange={onOpenChange} title={title}>
      <div className={styles.editor}>
        {previewTarget && (
          <div className={styles.editorTarget}>
            {(previewImage || CategoryIcon) && (
              <div className={styles.previewImage}>
                {CategoryIcon ? <CategoryIcon className={styles.categoryImage} aria-hidden="true" /> : <img src={previewImage ?? undefined} alt="" />}
              </div>
            )}
            <div>
              <div className={styles.targetName}>{previewTarget.name}</div>
              <div className={styles.targetMeta}>
                <MagnitLogo className={styles.storeLogo} aria-hidden="true" />
                {previewTarget.storeName ?? "Магнит"}
              </div>
            </div>
          </div>
        )}
        {!rule && targets.length > 1 && (
          <div className={styles.targetSection}>
            <div className={styles.targetChoicesTitle}>Что отслеживать?</div>
            <RadioGroup
              className={styles.targetChoices}
              aria-label="Что отслеживать?"
              value={String(selectedIndex)}
              onChange={(value) => setSelectedIndex(Number(value))}
            >
              {targets.map((target, index) => (
                <Radio className={styles.targetRadio} key={`${target.type}-${target.id}`} value={String(index)}>
                  <RadioIndicator checked={selectedIndex === index} className={styles.radioMark} />
                  <span className={styles.radioText}>
                    <span className={styles.radioTitle}>{target.type === "product" ? "Этот товар" : "Всю категорию"}</span>
                    <span className={styles.radioSubtitle}>{target.name}</span>
                  </span>
                </Radio>
              ))}
            </RadioGroup>
          </div>
        )}
        <DiscountSlider value={threshold} onChange={setThreshold} min={1} label="Скидка от" />
        <div className={styles.telegramHint}>Уведомления о скидках придут в Telegram</div>
        <button className={styles.primaryButton} type="button" disabled={isUpdating || targets.length === 0} onClick={() => void save()}>
          {isSaving ? "Сохраняем…" : "Сохранить"}
        </button>
        {rule && <button className={styles.deleteButton} type="button" disabled={isUpdating} onClick={() => void remove()}>Удалить отслеживание</button>}
      </div>
    </BottomSheet>
  )
}
