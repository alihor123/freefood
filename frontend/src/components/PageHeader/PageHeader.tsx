import { Link } from "react-router-dom"
import logo from "../../assets/logo.svg"
import styles from "./PageHeader.module.css"

type PageHeaderProps = {
  title: string
  variant?: "catalog" | "product"
}

export default function PageHeader({ title, variant }: PageHeaderProps) {
  const layout = variant === "catalog" ? styles.withLogo : variant === "product" ? styles.withBack : ""

  return (
    <header className={`${styles.header} ${layout}`}>
      {variant === "catalog" && <img className={styles.logo} src={logo} width={58} height={41} alt="" />}
      {variant === "product" && (
        <Link className={styles.back} to="/" aria-label="Вернуться в каталог">
          <span className={styles.arrow} aria-hidden="true" />
        </Link>
      )}
      <h1 className={styles.title}>{title}</h1>
    </header>
  )
}
