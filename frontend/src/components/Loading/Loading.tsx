import type { ReactNode } from "react"
import Spinner from "../../assets/icons/spinner.svg?react"
import styles from "./Loading.module.css"

// Показывает дуговой лоадер по центру, а сообщение и действия располагает под ним.
export default function Loading({ message, children }: { message: string, children?: ReactNode }) {
  return (
    <div className={styles.loadingBlock}>
      <Spinner className={styles.spinner} aria-hidden="true" />
      <div className={styles.details}>
        <div className={styles.message} role="status">{message}</div>
        {children}
      </div>
    </div>
  )
}
