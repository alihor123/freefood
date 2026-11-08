import type { ReactNode } from "react"
import Spinner from "../../assets/icons/spinner.svg?react"
import styles from "./Loading.module.css"

// Показывает дуговой лоадер по центру, а сообщение и действия располагает под ним.
export default function Loading({ message, children }: { message?: string, children?: ReactNode }) {
  return (
    <div className={styles.loadingBlock} role={message ? undefined : "status"} aria-label={message ? undefined : "Загрузка"}>
      <Spinner className={styles.spinner} aria-hidden="true" />
      {(message || children) && (
        <div className={styles.details}>
          {message && <div className={styles.message} role="status">{message}</div>}
          {children}
        </div>
      )}
    </div>
  )
}
