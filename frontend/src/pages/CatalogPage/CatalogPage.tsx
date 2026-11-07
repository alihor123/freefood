import logo from "../../assets/logo.svg"
import styles from "./CatalogPage.module.css"

export default function CatalogPage() {
  return (
    <div className={styles.header}>
      <img src={logo} width={58} height={41} alt="" />
      <h1>Продукты Даром</h1>
    </div>
  )
}
