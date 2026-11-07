import { Link } from "react-router-dom"
import styles from "./ProductPage.module.css"

export default function ProductPage() {
  return (
    <div className={styles.header}>
      <Link className={styles.back} to="/" aria-label="Вернуться в каталог">
        <span className={styles.arrow} aria-hidden="true" />
      </Link>
      <h1>Товар</h1>
    </div>
  )
}
