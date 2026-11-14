import { useEffect, useRef, useState } from "react"
import FullScreenSheet from "./FullScreenSheet/FullScreenSheet"
import { useCity } from "../contexts/CityContext"
import { useToast } from "../contexts/ToastContext"
import { Api } from "../services/api"
import { citySchema } from "../services/authSchema"
import { parseApiResponse } from "../services/response"
import { z } from "zod"
import BottomLoader from "./Loading/BottomLoader"
import CloseIcon from "../assets/icons/close.svg?react"
import styles from "./CityPicker.module.css"

type CityPickerProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
}

// Показывает список городов и сохраняет выбранный город.
export default function CityPicker({ open, onOpenChange }: CityPickerProps) {
  const { city, selectCity } = useCity()
  const { showToast } = useToast()
  // Поиск локален, блокировка защищает от двух одновременных смен города.
  const [query, setQuery] = useState("")
  const [saving, setSaving] = useState(false)
  // Хранит страницы городов для текущего запроса.
  const [cities, setCities] = useState<z.infer<typeof citySchema>[]>([])
  const [page, setPage] = useState(0)
  const [pages, setPages] = useState(0)
  const [loading, setLoading] = useState(false)
  const [citiesError, setCitiesError] = useState(false)
  // Нужны для бесконечной прокрутки и защиты от устаревших ответов.
  const listRef = useRef<HTMLDivElement>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const requestId = useRef(0)
  const savingRef = useRef(false)
  // Предотвращает повторную загрузку страницы до обновления состояния React.
  const loadingMoreRef = useRef(false)

  useEffect(function loadCitiesWhenOpened() {
    if (!open) return
    const id = requestId.current
    const timer = window.setTimeout(() => {
      async function loadFirstPage() {
        setLoading(true)
        setCitiesError(false)
        setCities([])
        setPage(0)
        loadingMoreRef.current = false
        const params = new URLSearchParams({ search: query.trim(), page: "1", page_size: "30" })
        try {
          const response = await Api.fetchGet(`/api/cities?${params}`, {}, false, true, false)
          const data = await parseApiResponse(response, z.object({ items: z.array(citySchema), pages: z.number() }))
          if (requestId.current !== id) return
          setCities(data.items)
          setPages(data.pages)
          setPage(1)
        } catch {
          if (requestId.current === id) setCitiesError(true)
        } finally {
          if (requestId.current === id) setLoading(false)
        }
      }
      void loadFirstPage()
    }, query ? 200 : 0)
    return () => window.clearTimeout(timer)
  }, [open, query])

  // Загружает следующие города при прокрутке к концу списка.
  useEffect(() => {
    const root = listRef.current
    const target = endRef.current
    if (!open || !root || !target || !page || page >= pages || loading || citiesError) return
    async function loadNextPage() {
      if (loadingMoreRef.current || page >= pages) return
      loadingMoreRef.current = true
      setLoading(true)
      setCitiesError(false)
      const nextPage = page + 1
      const id = requestId.current
      const params = new URLSearchParams({ search: query.trim(), page: String(nextPage), page_size: "30" })
      try {
        const response = await Api.fetchGet(`/api/cities?${params}`, {}, false, true, false)
        const data = await parseApiResponse(response, z.object({ items: z.array(citySchema), pages: z.number() }))
        if (requestId.current !== id) return
        setCities((current) => [...current, ...data.items])
        setPage(nextPage)
        setPages(data.pages)
      } catch {
        if (requestId.current === id) setCitiesError(true)
      } finally {
        if (requestId.current === id) {
          loadingMoreRef.current = false
          setLoading(false)
        }
      }
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) void loadNextPage()
    }, { root, rootMargin: "0px 0px 160px 0px" })
    observer.observe(target)
    return () => observer.disconnect()
  }, [open, page, pages, loading, query, citiesError])

  // Закрывает шторку и сбрасывает строку поиска.
  function changeOpen(next: boolean) {
    if (!next && !savingRef.current) {
      requestId.current += 1
      setQuery("")
    }
    if (!savingRef.current) onOpenChange(next)
  }

  // Сбрасывает результаты сразу, чтобы старый ответ не попал в новый поиск.
  function changeQuery(value: string) {
    requestId.current += 1
    loadingMoreRef.current = false
    setQuery(value)
  }

  // Выбирает город и сообщает об ошибке сохранения.
  async function chooseCity(id: number) {
    if (savingRef.current) return
    savingRef.current = true
    setSaving(true)
    try {
      await selectCity(id)
      setQuery("")
    }
    catch {
      showToast({ message: "Не удалось изменить город", type: "error" })
    }
    finally {
      setSaving(false)
      savingRef.current = false
    }
  }

  return (
    <FullScreenSheet open={open} onOpenChange={changeOpen} title="Выберите город">
      <div className={styles.searchField}>
        <input className={styles.search} value={query} onChange={(event) => changeQuery(event.target.value)}
          placeholder="Город" aria-label="Поиск города" disabled={saving} />
        {query && <button className={styles.clearSearch} type="button" onClick={() => changeQuery("")} aria-label="Очистить поиск города" disabled={saving}>
          <CloseIcon aria-hidden="true" />
        </button>}
      </div>
      {citiesError && !cities.length ? <div className={styles.state} role="status">Не удалось загрузить города</div>
        : loading && !cities.length ? <div className={styles.list} aria-label="Загружаем города" aria-busy="true">
          {Array.from({ length: 6 }, (_, index) => <div key={index} className={styles.skeleton} />)}
        </div>
        : cities.length ? <div className={styles.list} ref={listRef}>
          {cities.map((item) => (
            <button key={item.id} type="button" className={styles.city} disabled={saving}
              aria-pressed={city?.id === item.id} onClick={() => void chooseCity(item.id)}>
              <span>{item.name}</span>
              <span className={styles.region}>{item.region}</span>
            </button>
          ))}
          {loading && <BottomLoader />}
          {citiesError && <div className={styles.state} role="status">Не удалось загрузить ещё города</div>}
          <div ref={endRef} aria-hidden="true" />
        </div> : !loading && <div className={styles.state}>Город не найден</div>}
    </FullScreenSheet>
  )
}
