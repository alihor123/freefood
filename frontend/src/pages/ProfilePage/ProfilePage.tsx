import { useState } from "react"
import PageHeader from "../../components/PageHeader/PageHeader"
import { useToast } from "../../contexts/ToastContext"
import { useAuth } from "../../contexts/AuthContext"
import { authUserSchema } from "../../services/authSchema"
import { Api } from "../../services/api"
import { parseApiResponse } from "../../services/response"
import LocationIcon from "../../assets/icons/location.svg?react"
import styles from "./ProfilePage.module.css"

type AvatarProps = {
  user: NonNullable<ReturnType<typeof useAuth>["user"]>
  version: number
  initials: string
}

// Показывает фото профиля или инициалы, если фото недоступно.
function Avatar({ user, version, initials }: AvatarProps) {
  const [failed, setFailed] = useState(false)

  return (
    <div className={styles.avatar} aria-hidden="true">
      {user.has_avatar && !failed ? (
        <img
          className={styles.avatarImage}
          src={`/api/auth/avatar?v=${version}`}
          alt=""
          onError={() => setFailed(true)}
        />
      ) : null}
      {!user.has_avatar || failed ? <span>{initials}</span> : null}
    </div>
  )
}

// Показывает профиль и настройки уведомлений пользователя.
export default function ProfilePage() {
  const { user, updateUser, avatarVersion } = useAuth()
  const { showToast } = useToast()
  const [saving, setSaving] = useState(false)
  const displayName = user
    ? [user.first_name, user.last_name].filter(Boolean).join(" ")
    : ""
  const initials = user
    ? `${user.first_name[0] ?? ""}${user.last_name?.[0] ?? ""}`.toUpperCase()
    : ""

  // Сохраняет настройку на сервере и обновляет общий профиль.
  async function toggleNotifications() {
    if (!user || saving) return
    setSaving(true)
    try {
      const response = await Api.fetchPatch("/api/auth/me", {
        telegram_notifications_enabled: !user.telegram_notifications_enabled
      })
      updateUser(await parseApiResponse(response, authUserSchema))
    } catch {
      showToast({ type: "error", message: "Не удалось сохранить настройку" })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className={styles.page}>
      <PageHeader title="Профиль" />

      <div className={styles.content} role="region" aria-label="Профиль пользователя">
        {user ? (
          <div className={`${styles.card} ${styles.identity}`}>
            <Avatar key={avatarVersion} user={user} version={avatarVersion} initials={initials} />
            <div className={styles.identityText}>
              <div className={styles.name}>{displayName || `Пользователь ${user.telegram_id}`}</div>
              <div className={styles.username}>{user.username ? `@${user.username}` : "Имя пользователя не указано"}</div>
            </div>
          </div>
        ) : (
          <div className={styles.card}>
            <div className={styles.name}>Войдите через Telegram</div>
            <div className={styles.description}>Откройте приложение через Telegram, чтобы увидеть профиль и управлять уведомлениями.</div>
          </div>
        )}

        <div className={`${styles.card} ${styles.cityRow}`}>
          <div>
            <div className={styles.label}>Город</div>
            <div className={styles.city}><LocationIcon aria-hidden="true" /> Ханты-Мансийск</div>
          </div>
          <button className={styles.cityButton} type="button" onClick={() => showToast({ message: "Смена города в разработке" })}>
            Изменить
          </button>
        </div>

        {user && (
            <div className={`${styles.card} ${styles.settings}`}>
              <div>
                <div className={styles.settingTitle}>Уведомления в Telegram</div>
                <div className={styles.description}>Сообщать о новых скидках</div>
              </div>
              <button
                className={`${styles.switch} ${user.telegram_notifications_enabled ? styles.switchOn : ""}`}
                type="button"
                role="switch"
                aria-checked={user.telegram_notifications_enabled}
                aria-label="Уведомления в Telegram"
                disabled={saving}
                onClick={() => void toggleNotifications()}
              >
                <span className={styles.switchThumb} />
              </button>
            </div>
        )}
      </div>
    </div>
  )
}
