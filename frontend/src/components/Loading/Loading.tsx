import type { ReactNode } from "react"
import styles from "./Loading.module.css"

// Показывает дуговой лоадер по центру, а сообщение и действия располагает под ним.
export default function Loading({ message, children }: { message: string, children?: ReactNode }) {
  return (
    <div className={styles.loadingBlock}>
      <svg className={styles.spinner} viewBox="0 0 50 50" aria-hidden="true">
        <circle className={styles.spinnerCircle} cx="25" cy="25" r="20" fill="none" />
      </svg>
      <div className={styles.details}>
        <div className={styles.message} role="status">{message}</div>
        {children}
      </div>
    </div>
  )
}
