import { useEffect, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import { AnimatePresence, motion, useIsPresent } from "framer-motion"
import type { ReactNode } from "react"
import { z } from "zod"
import SearchIcon from "../../assets/icons/search.svg?react"
import CloseIcon from "../../assets/icons/close.svg?react"
import LocationIcon from "../../assets/icons/location.svg?react"
import { Api } from "../../services/api"
import { getTelegramInitData } from "../../services/helpers"
import { getPlatform, getVkLaunchParams } from "../../services/platform"
import { parseApiResponse } from "../../services/response"
import { useAuth } from "../../contexts/AuthContext"
import { useToast } from "../../contexts/ToastContext"
import { authUserSchema } from "../../services/authSchema"
import FavoriteLocationsPicker from "../../components/FavoriteLocations/FavoriteLocationsPicker"
import Logo from "../../assets/logo.svg?react"
import styles from "./RegisterPage.module.css"
import RadioIndicator from "../../components/RadioIndicator/RadioIndicator"

const citySchema = z.object({ id: z.number(), name: z.string(), region: z.string() })
const cityPageSchema = z.object({ items: z.array(citySchema), total: z.number(), page: z.number(), pages: z.number() })
type City = z.infer<typeof citySchema>

// Отключает уходящий шаг на время короткого перехода.
function StepPane({ children }: { children: ReactNode }) {
  const isPresent = useIsPresent()
  return <motion.div className={styles.stepContent} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.14, ease: "linear" }} inert={!isPresent}>{children}</motion.div>
}

// Собирает обязательный выбор города и необязательный список любимых адресов.
export default function RegisterPage({ returnTo = "/" }: { returnTo?: string }) {
  const { registration, completeRegistration } = useAuth()
  const navigate = useNavigate()
  const { showToast } = useToast()
  // Экран и черновик выбора сохраняются при переходе между шагами.
  const [step, setStep] = useState<1 | 2>(1)
  const [city, setCity] = useState<City | null>(registration?.city ?? null)
  const [query, setQuery] = useState("")
  const [cities, setCities] = useState<City[]>([])
  // Состояние выдачи и загрузки городов.
  const [page, setPage] = useState(1)
  const [pages, setPages] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  // Черновик сетевых адресов и отправки регистрации.
  const [favorites, setFavorites] = useState<Record<number, number[]>>({})
  const [saving, setSaving] = useState(false)
  const [favoritesReady, setFavoritesReady] = useState(false)
  // Защищает асинхронный поиск от старой выдачи и двойной подгрузки.
  const cityRequest = useRef(0)
  const loadingMoreRef = useRef(false)
  const listRef = useRef<HTMLDivElement>(null)

  // Запрашивает города без авторизованной сессии и отбрасывает устаревший поиск.
  useEffect(function loadCities() {
    const requestId = ++cityRequest.current
    setLoading(true)
    setError(false)
    const timer = window.setTimeout(async function fetchCities() {
      try {
        const response = await Api.fetchPost("/api/registration/cities", {
          init_data: getPlatform() === "vk" ? getVkLaunchParams() : getTelegramInitData(),
          platform: getPlatform() === "vk" ? "vk" : "telegram", search: query.trim() || null, page: 1, page_size: 30
        }, {}, false, false)
        const result = await parseApiResponse(response, cityPageSchema)
        if (cityRequest.current !== requestId) return
        setCities(result.items)
        setPage(result.page)
        setPages(result.pages)
      } catch {
        if (cityRequest.current === requestId) {
          setError(true)
          showToast({ message: "Не удалось загрузить города", type: "error" })
        }
      } finally {
        if (cityRequest.current === requestId) setLoading(false)
      }
    }, 200)
    return function cancelCitySearch() {
      window.clearTimeout(timer)
    }
  }, [query, showToast])

  // Автоматически загружает следующие города при прокрутке списка к концу.
  useEffect(function observeCityListEnd() {
    const root = listRef.current
    const target = root?.lastElementChild
    if (!root || !target || loading || page >= pages || error) return
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) void loadMoreCities()
    }, { root, rootMargin: "0px 0px 160px 0px" })
    observer.observe(target)
    return () => observer.disconnect()
  }, [cities, error, loading, page, pages])

  // Добавляет следующую страницу в текущую выдачу поиска.
  async function loadMoreCities() {
    if (loadingMoreRef.current || loading || page >= pages) return
    const requestId = cityRequest.current
    const requestedQuery = query.trim()
    loadingMoreRef.current = true
    setLoading(true)
    try {
      const response = await Api.fetchPost("/api/registration/cities", {
        init_data: getPlatform() === "vk" ? getVkLaunchParams() : getTelegramInitData(),
        platform: getPlatform() === "vk" ? "vk" : "telegram", search: query.trim() || null, page: page + 1, page_size: 30
      }, {}, false, false)
      const result = await parseApiResponse(response, cityPageSchema)
      if (cityRequest.current !== requestId || query.trim() !== requestedQuery) return
      setCities((current) => {
        const knownIds = new Set(current.map((item) => item.id))
        return [...current, ...result.items.filter((item) => !knownIds.has(item.id))]
      })
      setPage(result.page)
      setPages(result.pages)
    } catch {
      if (cityRequest.current === requestId) {
        setError(true)
        showToast({ message: "Не удалось загрузить города", type: "error" })
      }
    } finally {
      loadingMoreRef.current = false
      if (cityRequest.current === requestId) setLoading(false)
    }
  }

  // Отправляет выбор и обновляет контекст авторизации после регистрации.
  async function finish(skip: boolean) {
    if (!city || saving) return
    setSaving(true)
    try {
      const registrationResponse = await Api.fetchPost("/api/auth/register", {
        init_data: getPlatform() === "vk" ? getVkLaunchParams() : getTelegramInitData(),
        platform: getPlatform() === "vk" ? "vk" : "telegram", city_id: city.id,
        selected_location_ids: skip ? [] : Object.values(favorites).flat(), skip
      }, {}, false, false)
      await Api.rememberTokens(registrationResponse)
      const response = await Api.fetchGet("/api/auth/me")
      const user = await parseApiResponse(response, authUserSchema)
      completeRegistration(user)
      navigate(returnTo, { replace: true })
    } catch {
      showToast({ message: "Не удалось завершить регистрацию. Попробуйте ещё раз.", type: "error" })
    } finally {
      setSaving(false)
    }
  }

  // Изменение города очищает адреса, относящиеся к прежнему городу.
  function changeCity(next: City) {
    if (city?.id !== next.id) setFavorites({})
    setCity(next)
  }

  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <Logo className={styles.logo} aria-hidden="true" />
        <div className={styles.brandGroup}>
          <span className={styles.brand}>Продукты Даром</span>
          <span className={styles.step}>Шаг {step} из 2</span>
        </div>
      </header>
      <section className={styles.content}>
        <AnimatePresence mode="sync" initial={false}>
        <StepPane key={step}>
        {step === 1 ? <>
          <div className={styles.intro}>
            <div className={styles.title} role="heading" aria-level={1}>Выберите город</div>
          </div>
          <label className={styles.search}>
            <SearchIcon aria-hidden="true" />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Поиск города" aria-label="Поиск города" />
            {query && <button type="button" className={styles.clearSearch} aria-label="Очистить поиск" onClick={() => setQuery("")}><CloseIcon aria-hidden="true" /></button>}
          </label>
          <div className={styles.cityList} ref={listRef}>
            {cities.map((item) => <button type="button" key={item.id} className={styles.city} aria-pressed={city?.id === item.id} onClick={() => changeCity(item)}>
              <span>{item.name}<small>{item.region}</small></span><RadioIndicator checked={city?.id === item.id} />
            </button>)}
            {loading && <div className={styles.state}>Загружаем города…</div>}
            {error && <div className={styles.state}>Список городов временно недоступен</div>}
            {!loading && !error && cities.length === 0 && <div className={styles.state}>Город не найден</div>}
          </div>
        </> : <>
          <div className={styles.intro}>
            <div className={styles.title} role="heading" aria-level={1}>Выберите магазины</div>
            <div className={styles.description}>Отметьте магазины, предложения которых хотите видеть</div>
          </div>
          <button type="button" className={styles.cityRow} onClick={() => setStep(1)}>
            <span className={styles.selectedCityName}><LocationIcon aria-hidden="true" />{city?.name}</span><span>Изменить</span>
          </button>
          <div className={styles.storeList}>
            {city && <FavoriteLocationsPicker cityId={city.id} registration value={favorites} onChange={setFavorites} onReady={setFavoritesReady} />}
          </div>
        </>}
        </StepPane>
        </AnimatePresence>
      </section>
      <footer className={styles.footer}>
        {step === 1 ? <button type="button" className={styles.primary} disabled={!city} onClick={() => setStep(2)}>Продолжить</button> : <>
          <div className={styles.help}>Если пропустить, выберем до {registration?.limit ?? 0} случайных адресов каждой сети в вашем городе.</div>
          <button type="button" className={styles.primary} disabled={saving || !favoritesReady} onClick={() => void finish(false)}>
            {saving ? <><span className={styles.spinner} aria-hidden="true" />Сохраняем…</> : "Начать пользоваться"}
          </button>
          <button type="button" className={styles.skip} disabled={saving} onClick={() => void finish(true)}>Пропустить</button>
        </>}
      </footer>
    </main>
  )
}
