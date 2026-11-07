import { Link, NavLink, useMatch } from 'react-router-dom'
import styles from './Footer.module.css'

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
        <span className={`${styles.icon} ${styles.homeIcon}`} aria-hidden="true" />
        <span className={styles.label}>Каталог</span>
      </Link>
      <NavLink
        to="/tracking"
        className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ''}`}
      >
        <span className={`${styles.icon} ${styles.trackingIcon}`} aria-hidden="true" />
        <span className={styles.label}>Отслеживания</span>
      </NavLink>
      <NavLink
        to="/profile"
        className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ''}`}
      >
        <span className={`${styles.icon} ${styles.profileIcon}`} aria-hidden="true" />
        <span className={styles.label}>Профиль</span>
      </NavLink>
    </nav>
  )
}
