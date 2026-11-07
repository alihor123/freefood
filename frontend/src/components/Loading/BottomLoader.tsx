import Spinner from "../../assets/icons/spinner.svg?react"
import styles from "./Loading.module.css"

export default function BottomLoader() {
  return (
    <div className={styles.bottomArea} role="status" aria-label="Загружаем ещё">
      <div className={styles.bottomShell}>
        <Spinner className={styles.bottomSpinner} aria-hidden="true" />
      </div>
    </div>
  )
}
