import { Link } from "react-router-dom"
import styles from "./ProductPage.module.css"

export default function ProductPage() {
  return (
    <header className={styles.header}>
      <Link className={styles.back} to="/" aria-label="Вернуться в каталог">
        <span className={styles.arrow} aria-hidden="true" />
      </Link>
      <div className="page-title page-title--centered" role="heading" aria-level={1}>Товар</div>
    </header>
  )
}
