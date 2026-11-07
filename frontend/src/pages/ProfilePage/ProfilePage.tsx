import { useAuth } from "../../features/auth/AuthProvider"
import styles from "./ProfilePage.module.css"

export default function ProfilePage() {
  const { status, user, retry, error } = useAuth()
  const displayName = user
    ? [user.first_name, user.last_name].filter(Boolean).join(" ")
    : ""

  return (
    <>
      <header>
        <div className="page-title page-title--centered" role="heading" aria-level={1}>Профиль</div>
      </header>

      <section className={styles.content} aria-label="Профиль пользователя">
        {status === "loading" && (
          <p className={styles.message} role="status" aria-live="polite">
            Загружаем профиль…
          </p>
        )}

        {status === "authenticated" && user && (
          <div className={styles.card}>
            <p className={styles.name}>{displayName || `Пользователь ${user.telegram_id}`}</p>
            {user.username ? (
              <p className={styles.username}>@{user.username}</p>
            ) : (
              <p className={styles.username}>Имя пользователя не указано</p>
            )}
          </div>
        )}

        {status === "guest" && (
          <div className={styles.card}>
            <p className={styles.name}>Вы не авторизованы</p>
            <p className={styles.description}>
              Откройте это приложение через Telegram, чтобы увидеть профиль.
            </p>
          </div>
        )}

        {status === "error" && (
          <div className={styles.error} role="alert">
            <p>{error || "Не удалось загрузить профиль."}</p>
            <button className={styles.retry} type="button" onClick={() => void retry()}>
              Повторить
            </button>
          </div>
        )}
      </section>
    </>
  )
}
