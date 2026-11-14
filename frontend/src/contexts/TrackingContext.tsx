import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { useAuth } from "./AuthContext"
import { useCity } from "./CityContext"
import { useToast } from "./ToastContext"
import { loadTracking, updateTracking, type TrackingRule } from "../pages/TrackingPage/tracking.api"

type TrackingStateValue = {
  rules: TrackingRule[]
  isLoading: boolean
  hasError: boolean
  trackedProductIds: Set<number>
  productRules: Map<number, TrackingRule>
  categoryRules: Map<number, TrackingRule>
  updatingRuleIds: Set<number>
  toggleRule: (rule: TrackingRule) => Promise<void>
  applyRule: (rule: TrackingRule) => void
  removeRule: (id: number) => void
}

const TrackingStateContext = createContext<TrackingStateValue | null>(null)

// Предоставляет общие правила отслеживания страницам приложения.
export function TrackingStateProvider({ children }: { children: ReactNode }) {
  const { favoritesVersion } = useCity()
  const { status, user } = useAuth()
  const userId = user?.id
  const { showToast } = useToast()
  // Общий список загружается сразу после входа, до открытия редактора.
  const [rules, setRules] = useState<TrackingRule[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [hasError, setHasError] = useState(false)
  const [updatingRuleIds, setUpdatingRuleIds] = useState(() => new Set<number>())
  const pendingToggles = useRef(new Map<number, TrackingRule>())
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

  // Меняет состояние правила сразу и откатывает его при ошибке сохранения.
  async function toggleRule(rule: TrackingRule) {
    if (status !== "authenticated" || pendingToggles.current.has(rule.id)) return

    pendingToggles.current.set(rule.id, rule)
    setUpdatingRuleIds(new Set(pendingToggles.current.keys()))
    const is_active = !rule.is_active
    applyRule({ ...rule, is_active })

    try {
      const updatedRule = await updateTracking(rule.id, { is_active })
      if (pendingToggles.current.get(rule.id) === rule) applyRule(updatedRule)
    } catch (error) {
      if (pendingToggles.current.get(rule.id) !== rule) return
      applyRule(rule)
      showToast({ message: error instanceof Error ? error.message : "Не удалось изменить отслеживание", type: "error" })
    } finally {
      if (pendingToggles.current.get(rule.id) === rule) {
        pendingToggles.current.delete(rule.id)
        setUpdatingRuleIds(new Set(pendingToggles.current.keys()))
      }
    }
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
    if (pendingToggles.current.size > 0) {
      pendingToggles.current.clear()
      setUpdatingRuleIds(new Set())
    }
    if (status === "authenticated") void refreshTrackedProducts()
    else {
      setIsLoading(false)
      setRules([])
      setHasError(false)
    }
  }, [refreshTrackedProducts, status, userId, favoritesVersion])

  // Индексы включают и выключенные правила: их редактируем вместо создания дубликата.
  const { trackedProductIds, productRules, categoryRules } = useMemo(function indexTrackedProducts() {
    const productRules = new Map<number, TrackingRule>()
    const categoryRules = new Map<number, TrackingRule>()
    const trackedProductIds = new Set<number>()
    for (const rule of rules) {
      if (rule.product_id === null) {
        if (rule.category_id !== null) categoryRules.set(rule.category_id, rule)
        continue
      }
      productRules.set(rule.product_id, rule)
      if (rule.is_active) trackedProductIds.add(rule.product_id)
    }
    return { trackedProductIds, productRules, categoryRules }
  }, [rules])

  return (
    <TrackingStateContext.Provider value={{ rules, isLoading, hasError, trackedProductIds, productRules, categoryRules, updatingRuleIds, toggleRule, applyRule, removeRule }}>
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
