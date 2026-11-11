import styles from "./RadioIndicator.module.css"

type RadioIndicatorProps = {
  checked: boolean
  className?: string
}

export default function RadioIndicator({ checked, className }: RadioIndicatorProps) {
  // Показывает состояние выбора единообразным индикатором.
  return (
    <span className={[styles.indicator, checked && styles.checked, className].filter(Boolean).join(" ")} aria-hidden="true" />
  )
}
