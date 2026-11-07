import logo from "../../assets/logo.svg"
import styles from "./CatalogPage.module.css"

export default function CatalogPage() {
  return (
    <header className={styles.header}>
      <img className={styles.logo} src={logo} alt="" />
      <div className="page-title" role="heading" aria-level={1}>Продукты Даром</div>
    </header>
  )
}
