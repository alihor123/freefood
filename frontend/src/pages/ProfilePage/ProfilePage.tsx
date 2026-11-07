import { useAuth } from "../../features/auth/AuthProvider"
import styles from "./ProfilePage.module.css"

export default function ProfilePage() {
  const { status, user, retry } = useAuth()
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
          <div className={styles.loading} role="status" aria-label="Загружаем профиль" aria-busy="true">
            <div className={styles.skeleton} aria-hidden="true">
              <div className={styles.skeletonName} />
              <div className={styles.skeletonDetails} />
            </div>
          </div>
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

        {(status === "error" || status === "reconnecting") && (
          <div className={styles.connection} role="status" aria-live="polite">
            <span className={styles.spinner} aria-hidden="true" />
            <p className={styles.message}>
              {status === "reconnecting" ? "Ждём ответа сервера…" : "Не удалось войти. Попробуйте ещё раз."}
            </p>
            {status === "error" && (
              <button className={styles.retry} type="button" onClick={() => void retry()}>
                Повторить
              </button>
            )}
          </div>
        )}
      </section>
    </>
  )
}
