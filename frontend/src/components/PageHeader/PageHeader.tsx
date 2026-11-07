import type { ReactNode } from "react"
import NotificationsButton from "../Notifications/NotificationsButton"
import styles from "./PageHeader.module.css"

type PageHeaderProps = {
  title: string
  leading?: ReactNode
  brand?: boolean
}

export default function PageHeader({ title, leading, brand }: PageHeaderProps) {
  return (
    <header className={styles.header}>
      {leading}
      <div className={brand ? styles.brandTitle : styles.title} role="heading" aria-level={1}>
        {title}
      </div>
      <NotificationsButton />
    </header>
  )
}
