import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { useAuth } from "./AuthContext"
import { loadTracking, type TrackingRule } from "../pages/TrackingPage/tracking.api"

type TrackingStateValue = {
  rules: TrackingRule[]
  isLoading: boolean
  hasError: boolean
  trackedProductIds: Set<number>
  productRules: Map<number, TrackingRule>
  applyRule: (rule: TrackingRule) => void
  removeRule: (id: number) => void
}

const TrackingStateContext = createContext<TrackingStateValue | null>(null)

// Предоставляет общие правила отслеживания страницам приложения.
export function TrackingStateProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth()
  const [rules, setRules] = useState<TrackingRule[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [hasError, setHasError] = useState(false)
  const request = useRef<Promise<void> | null>(null)
  const generation = useRef(0)

  // Загружает правила один раз для текущей сессии.
  const refreshTrackedProducts = useCallback(function refreshTrackedProducts() {
    if (status !== "authenticated") return Promise.resolve()
    if (request.current) return request.current

    const currentGeneration = generation.current
    setIsLoading(true)
    setHasError(false)

    // Применяет результат запроса, пока он относится к текущей сессии.
    async function loadTrackingRules() {
      try {
        const { items } = await loadTracking()
        if (generation.current === currentGeneration) setRules(items)
      }
      catch {
        if (generation.current === currentGeneration) setHasError(true)
      }
      finally {
        if (generation.current === currentGeneration) {
          setIsLoading(false)
          request.current = null
        }
      }
    }

    const pending = loadTrackingRules()
    request.current = pending
    return pending
  }, [status])

  // Синхронизирует добавленное или изменённое правило.
  function applyRule(rule: TrackingRule) {
    generation.current += 1
    request.current = null
    setIsLoading(false)
    setRules((current) => current.some((item) => item.id === rule.id)
      ? current.map((item) => item.id === rule.id ? rule : item)
      : [...current, rule])
  }

  // Удаляет правило и делает устаревший ответ загрузки неактуальным.
  function removeRule(id: number) {
    generation.current += 1
    request.current = null
    setIsLoading(false)
    setRules((current) => current.filter((item) => item.id !== id))
  }

  // Загружает правила после входа и очищает их после выхода.
  useEffect(function loadRulesForSession() {
    generation.current += 1
    request.current = null
    if (status === "authenticated") void refreshTrackedProducts()
    else {
      setIsLoading(false)
      setRules([])
      setHasError(false)
    }
  }, [refreshTrackedProducts, status])

  // Строит быстрые индексы отслеживаемых товаров.
  const { trackedProductIds, productRules } = useMemo(function indexTrackedProducts() {
    const productRules = new Map<number, TrackingRule>()
    const trackedProductIds = new Set<number>()
    for (const rule of rules) {
      if (rule.product_id === null) continue
      productRules.set(rule.product_id, rule)
      if (rule.is_active) trackedProductIds.add(rule.product_id)
    }
    return { trackedProductIds, productRules }
  }, [rules])

  return (
    <TrackingStateContext.Provider value={{ rules, isLoading, hasError, trackedProductIds, productRules, applyRule, removeRule }}>
      {children}
    </TrackingStateContext.Provider>
  )
}

// Возвращает состояние отслеживания внутри провайдера.
export function useTrackingState() {
  const context = useContext(TrackingStateContext)
  if (!context) throw new Error("useTrackingState must be used within TrackingStateProvider")
  return context
}
