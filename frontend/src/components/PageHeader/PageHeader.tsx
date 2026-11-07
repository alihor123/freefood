import { Link } from "react-router-dom"
import logo from "../../assets/logo.svg"
import styles from "./PageHeader.module.css"

type PageHeaderProps = {
  title: string
  showCatalogBack?: boolean
}

export default function PageHeader({ title, showCatalogBack }: PageHeaderProps) {
  return (
    <header className={styles.header}>
      <img className={styles.logo} src={logo} width={58} height={41} alt="" />
      <h1 className={styles.title}>{title}</h1>
      {showCatalogBack && (
        <Link className={styles.back} to="/" aria-label="Вернуться в каталог">
          <span className={styles.arrow} aria-hidden="true" />
        </Link>
      )}
    </header>
  )
}
