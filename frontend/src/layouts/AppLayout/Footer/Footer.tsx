import { useMatch, useNavigate } from 'react-router-dom'
import HomeIcon from '../../../assets/navigation/home.svg?react'
import NotificationsIcon from '../../../assets/navigation/notifications.svg?react'
import PersonIcon from '../../../assets/navigation/person.svg?react'
import HomeActiveIcon from '../../../assets/navigation/home-active.svg?react'
import NotificationsActiveIcon from '../../../assets/navigation/notifications-active.svg?react'
import PersonActiveIcon from '../../../assets/navigation/person-active.svg?react'
import styles from './Footer.module.css'

// Показывает основную навигацию приложения.
export default function Footer() {
  const navigate = useNavigate()
  const isCatalogPage = Boolean(useMatch('/'))
  const isProductPage = Boolean(useMatch('/products/:productId'))
  const isTrackingActive = Boolean(useMatch('/tracking'))
  const isProfileActive = Boolean(useMatch('/profile'))
  const isCatalogActive = isCatalogPage || isProductPage

  return (
    <nav className={styles.footer} aria-label="Основная навигация">
      <button
        type="button"
        onClick={() => {
          if (!isCatalogActive) navigate('/', { replace: true })
        }}
        className={isCatalogActive ? `${styles.link} ${styles.active}` : styles.link}
        aria-current={isCatalogActive ? (isCatalogPage ? 'page' : 'location') : undefined}
      >
        {isCatalogActive ? <HomeActiveIcon className={styles.icon} aria-hidden="true" /> : <HomeIcon className={styles.icon} aria-hidden="true" />}
        <span className={styles.label}>Каталог</span>
      </button>
      <button
        type="button"
        onClick={() => {
          if (!isTrackingActive) navigate('/tracking', { replace: true })
        }}
        className={isTrackingActive ? `${styles.link} ${styles.active}` : styles.link}
        aria-current={isTrackingActive ? 'page' : undefined}
      >
        {isTrackingActive ? <NotificationsActiveIcon className={styles.icon} aria-hidden="true" /> : <NotificationsIcon className={styles.icon} aria-hidden="true" />}
        <span className={styles.label}>Отслеживания</span>
      </button>
      <button
        type="button"
        onClick={() => {
          if (!isProfileActive) navigate('/profile', { replace: true })
        }}
        className={isProfileActive ? `${styles.link} ${styles.active}` : styles.link}
        aria-current={isProfileActive ? 'page' : undefined}
      >
        {isProfileActive ? <PersonActiveIcon className={styles.icon} aria-hidden="true" /> : <PersonIcon className={styles.icon} aria-hidden="true" />}
        <span className={styles.label}>Профиль</span>
      </button>
    </nav>
  )
}
