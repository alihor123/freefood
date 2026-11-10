import { useEffect, useRef, useState } from "react"
import BottomSheet from "./BottomSheet/BottomSheet"
import { useCity } from "../contexts/CityContext"
import { useToast } from "../contexts/ToastContext"
import styles from "./CityPicker.module.css"

type CityPickerProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
}

// Показывает список городов и сохраняет выбранный город.
export default function CityPicker({ open, onOpenChange }: CityPickerProps) {
  const { city, cities, citiesError, loadCities, selectCity } = useCity()
  const { showToast } = useToast()
  // Поиск локален, блокировка защищает от двух одновременных смен города.
  const [query, setQuery] = useState("")
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)

  useEffect(function loadCitiesWhenOpened() {
    if (!open) return
    void loadCities()
    // Повторяет загрузку после возврата сети или приложения на экран.
    function retryCityList() {
      if (document.visibilityState === "visible") void loadCities()
    }
    window.addEventListener("online", retryCityList)
    document.addEventListener("visibilitychange", retryCityList)
    return function stopWatchingConnection() {
      window.removeEventListener("online", retryCityList)
      document.removeEventListener("visibilitychange", retryCityList)
    }
  }, [open, loadCities])

  const search = query.trim().toLocaleLowerCase("ru").replaceAll("ё", "е")
  const filtered = cities?.filter((item) =>
    item.name.toLocaleLowerCase("ru").replaceAll("ё", "е").includes(search)
  )

  // Закрывает шторку и сбрасывает строку поиска.
  function changeOpen(next: boolean) {
    if (!next && !savingRef.current) setQuery("")
    if (!savingRef.current) onOpenChange(next)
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
    <BottomSheet open={open} onOpenChange={changeOpen} title="Выберите город" size="tall">
      <input className={styles.search} value={query} onChange={(event) => setQuery(event.target.value)}
        placeholder="Город" aria-label="Поиск города" disabled={saving} />
      {citiesError ? <div className={styles.state} role="status">Не удалось загрузить города</div>
        : !filtered ? <div className={styles.list} aria-label="Загружаем города" aria-busy="true">
          {Array.from({ length: 6 }, (_, index) => <div key={index} className={styles.skeleton} />)}
        </div>
        : filtered.length ? <div className={styles.list}>
          {filtered.map((item) => (
            <button key={item.id} type="button" className={styles.city} disabled={saving}
              aria-pressed={city?.id === item.id} onClick={() => void chooseCity(item.id)}>
              <span>{item.name}</span>
              <span className={styles.region}>{item.region}</span>
            </button>
          ))}
        </div> : <div className={styles.state}>Город не найден</div>}
    </BottomSheet>
  )
}
