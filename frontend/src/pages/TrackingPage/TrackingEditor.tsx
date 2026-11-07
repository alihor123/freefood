import { useEffect, useState } from "react"
import { ApiError } from "../../services/api"
import { useToast } from "../../components/Toast/ToastProvider"
import BottomSheet from "../../components/BottomSheet/BottomSheet"
import DiscountSlider from "../../components/DiscountSlider/DiscountSlider"
import { useAuth } from "../../features/auth/AuthProvider"
import { createTracking, deleteTracking, updateTracking, type TrackingRule } from "./tracking.api"
import styles from "./TrackingPage.module.css"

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
  onSaved?: () => void
}

export default function TrackingEditor({ open, onOpenChange, targets, rule, onSaved }: TrackingEditorProps) {
  const [selectedIndex, setSelectedIndex] = useState(0)
  const [threshold, setThreshold] = useState(rule?.min_discount_percent ?? 10)
  const [isSaving, setIsSaving] = useState(false)
  const { showToast } = useToast()
  const { user } = useAuth()

  useEffect(() => {
    if (open) {
      setSelectedIndex(0)
      setThreshold(rule?.min_discount_percent ?? 10)
    }
  }, [open, rule])

  const save = async () => {
    const target = targets[selectedIndex]
    if (!target || isSaving) return
    setIsSaving(true)
    try {
      if (rule) await updateTracking(rule.id, { min_discount_percent: threshold })
      else await createTracking(target, threshold)
      showToast({ message: rule ? "Настройки отслеживания сохранены" : "Отслеживание добавлено", type: "success" })
      onOpenChange(false)
      onSaved?.()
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

  const remove = async () => {
    if (!rule || isSaving) return
    setIsSaving(true)
    try {
      await deleteTracking(rule.id)
      showToast({ message: "Отслеживание удалено", type: "success" })
      onOpenChange(false)
      onSaved?.()
    } catch (error) {
      showToast({ message: error instanceof Error ? error.message : "Не удалось удалить отслеживание", type: "error" })
    } finally {
      setIsSaving(false)
    }
  }

  const title = rule ? "Настроить отслеживание" : "Новое отслеживание"
  if (!user) {
    return <BottomSheet open={open} onOpenChange={onOpenChange} title={title}>
      <div className={styles.editor}>Откройте приложение через Telegram, чтобы отслеживать скидки</div>
    </BottomSheet>
  }

  return (
    <BottomSheet open={open} onOpenChange={onOpenChange} title={title}>
      <div className={styles.editor}>
        {!rule && targets.length > 1 && (
          <div className={styles.targetChoices} aria-label="Выберите цель отслеживания">
            {targets.map((target, index) => (
              <button
                className={selectedIndex === index ? styles.targetChoiceActive : styles.targetChoice}
                key={`${target.type}-${target.id}`}
                type="button"
                onClick={() => setSelectedIndex(index)}
              >
                {target.type === "product" ? "Товар" : "Категория"}: {target.name}
              </button>
            ))}
          </div>
        )}
        {targets[selectedIndex] && (
          <div className={styles.editorTarget}>
            {targets[selectedIndex].imageUrl && <img src={targets[selectedIndex].imageUrl ?? undefined} alt="" />}
            <div>
              <div className={styles.targetName}>{targets[selectedIndex].name}</div>
              <div className={styles.targetMeta}>{targets[selectedIndex].storeName ?? "Отслеживание скидки"}</div>
            </div>
          </div>
        )}
        <DiscountSlider value={threshold} onChange={setThreshold} min={1} label="Минимальная скидка" />
        <button className={styles.primaryButton} type="button" disabled={isSaving || targets.length === 0} onClick={() => void save()}>
          {isSaving ? "Сохраняем…" : rule ? "Сохранить" : "Начать отслеживание"}
        </button>
        {rule && <button className={styles.deleteButton} type="button" disabled={isSaving} onClick={() => void remove()}>Удалить отслеживание</button>}
      </div>
    </BottomSheet>
  )
}
