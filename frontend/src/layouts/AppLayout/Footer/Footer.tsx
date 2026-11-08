import { Link, NavLink, useMatch } from 'react-router-dom'
import HomeIcon from '../../../assets/navigation/home.svg?react'
import NotificationsIcon from '../../../assets/navigation/notifications.svg?react'
import PersonIcon from '../../../assets/navigation/person.svg?react'
import styles from './Footer.module.css'

type LinkClassNameProps = { isActive: boolean }

// Показывает основную навигацию приложения.
export default function Footer() {
  const isCatalogPage = Boolean(useMatch('/'))
  const isProductPage = Boolean(useMatch('/products/:productId'))
  const isCatalogActive = isCatalogPage || isProductPage

  return (
    <nav className={styles.footer} aria-label="Основная навигация">
      <Link
        to="/"
        className={isCatalogActive ? `${styles.link} ${styles.active}` : styles.link}
        aria-current={isCatalogActive ? (isCatalogPage ? 'page' : 'location') : undefined}
      >
        <HomeIcon className={styles.icon} aria-hidden="true" />
        <span className={styles.label}>Каталог</span>
      </Link>
      <NavLink
        to="/tracking"
        className={trackingLinkClassName}
      >
        <NotificationsIcon className={styles.icon} aria-hidden="true" />
        <span className={styles.label}>Отслеживания</span>
      </NavLink>
      <NavLink
        to="/profile"
        className={profileLinkClassName}
      >
        <PersonIcon className={styles.icon} aria-hidden="true" />
        <span className={styles.label}>Профиль</span>
      </NavLink>
    </nav>
  )
}

// Возвращает оформление ссылки на отслеживания.
function trackingLinkClassName({ isActive }: LinkClassNameProps) {
  return `${styles.link} ${isActive ? styles.active : ''}`
}

// Возвращает оформление ссылки на профиль.
function profileLinkClassName({ isActive }: LinkClassNameProps) {
  return `${styles.link} ${isActive ? styles.active : ''}`
}
