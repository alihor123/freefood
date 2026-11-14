import { useState } from "react"
import PageHeader from "../../components/PageHeader/PageHeader"
import { useAuth } from "../../contexts/AuthContext"
import ChevronRight from "../../assets/icons/chevron-right.svg?react"
import LocationIcon from "../../assets/icons/location.svg?react"
import styles from "./ProfilePage.module.css"
import { useCity } from "../../contexts/CityContext"

type AvatarProps = {
  url: string | null
  initials: string
}

// Показывает фото профиля или инициалы, если фото недоступно.
function Avatar({ url, initials }: AvatarProps) {
  const [failed, setFailed] = useState(false)

  return (
    <div className={styles.avatar} aria-hidden="true">
      {url && !failed ? (
        <img className={styles.avatarImage} src={url} alt="" onError={() => setFailed(true)} />
      ) : (
        <span>{initials}</span>
      )}
    </div>
  )
}

// Показывает профиль и настройки уведомлений пользователя.
export default function ProfilePage() {
  const { user, avatarUrl, savingNotifications, toggleNotifications } = useAuth()
  const { city, setPickerOpen, setFavoritesOpen } = useCity()
  if (!user) return null
  const displayName = [user.first_name, user.last_name].filter(Boolean).join(" ")
  const initials = `${user.first_name[0] ?? ""}${user.last_name?.[0] ?? ""}`.toUpperCase()

  return (
    <div className={styles.page}>
      <PageHeader title="Профиль" />

      <div className={styles.content} role="region" aria-label="Профиль пользователя">
        <div className={`${styles.card} ${styles.identity}`}>
          <Avatar key={avatarUrl} url={avatarUrl} initials={initials} />
          <div className={styles.identityText}>
            <div className={styles.name}>{displayName || `Пользователь ${user.external_id}`}</div>
            <div className={styles.username}>{user.username ? `@${user.username}` : "Имя пользователя не указано"}</div>
          </div>
        </div>

        <button type="button" className={`${styles.card} ${styles.cityRow}`} onClick={() => setPickerOpen(true)}>
          <div>
            <div className={styles.label}>Город</div>
            <div className={styles.city}><LocationIcon aria-hidden="true" /> {city?.name ?? "Город не выбран"}</div>
          </div>
          <ChevronRight className={styles.rowArrow} aria-hidden="true" />
        </button>

        <button className={`${styles.card} ${styles.favoritesButton}`} type="button"
          onClick={() => setFavoritesOpen(true)} disabled={!city}>
          <span className={styles.favoritesText}>
            <span className={styles.favoritesTitle}>Мои магазины</span>
            <span className={styles.favoritesHint}>Выбрать любимые магазины и адреса</span>
          </span>
          <ChevronRight className={styles.rowArrow} aria-hidden="true" />
        </button>

        <div className={`${styles.card} ${styles.settings}`}>
          <div>
            <div className={styles.settingTitle}>Уведомления в {user.platform === "vk" ? "VK" : "Telegram"}</div>
            <div className={styles.description}>Сообщать о новых скидках</div>
          </div>
          <button
            className={`${styles.switch} ${user.notifications_enabled ? styles.switchOn : ""}`}
            type="button"
            role="switch"
            aria-checked={user.notifications_enabled}
            aria-label={`Уведомления в ${user.platform === "vk" ? "VK" : "Telegram"}`}
            disabled={savingNotifications}
            onClick={() => void toggleNotifications()}
          >
            <span className={styles.switchThumb} />
          </button>
        </div>
      </div>
    </div>
  )
}
