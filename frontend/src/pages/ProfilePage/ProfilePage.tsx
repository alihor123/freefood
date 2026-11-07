import { useState } from "react"
import PageHeader from "../../components/PageHeader/PageHeader"
import { useToast } from "../../components/Toast/ToastProvider"
import { useAuth } from "../../features/auth/AuthProvider"
import { authUserSchema } from "../../features/auth/authSchema"
import { Api } from "../../services/api"
import { parseApiResponse } from "../../services/response"
import LocationIcon from "../../assets/icons/location.svg?react"
import styles from "./ProfilePage.module.css"

function Avatar({ user, version, initials }: { user: NonNullable<ReturnType<typeof useAuth>["user"]>; version: number; initials: string }) {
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

      <section className={styles.content} aria-label="Профиль пользователя">
        {user ? (
          <div className={`${styles.card} ${styles.identity}`}>
            <Avatar key={avatarVersion} user={user} version={avatarVersion} initials={initials} />
            <div className={styles.identityText}>
              <p className={styles.name}>{displayName || `Пользователь ${user.telegram_id}`}</p>
              <p className={styles.username}>{user.username ? `@${user.username}` : "Имя пользователя не указано"}</p>
            </div>
          </div>
        ) : (
          <div className={styles.card}>
            <p className={styles.name}>Войдите через Telegram</p>
            <p className={styles.description}>Откройте приложение через Telegram, чтобы увидеть профиль и управлять уведомлениями.</p>
          </div>
        )}

        <div className={`${styles.card} ${styles.cityRow}`}>
          <div>
            <p className={styles.label}>Город</p>
            <p className={styles.city}><LocationIcon aria-hidden="true" /> Ханты-Мансийск</p>
          </div>
          <button className={styles.cityButton} type="button" onClick={() => showToast({ message: "Смена города в разработке" })}>
            Изменить
          </button>
        </div>

        {user && (
            <div className={`${styles.card} ${styles.settings}`}>
              <div>
                <p className={styles.settingTitle}>Уведомления в Telegram</p>
                <p className={styles.description}>Сообщать о новых скидках</p>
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
      </section>
    </div>
  )
}
