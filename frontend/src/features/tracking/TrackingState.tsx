import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { useAuth } from "../auth/AuthProvider"
import { loadTracking, type TrackingRule } from "../../pages/TrackingPage/tracking.api"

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

export function TrackingStateProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth()
  const [rules, setRules] = useState<TrackingRule[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [hasError, setHasError] = useState(false)
  const request = useRef<Promise<void> | null>(null)
  const generation = useRef(0)

  const refreshTrackedProducts = useCallback(function refreshTrackedProducts() {
    if (status !== "authenticated") return Promise.resolve()
    if (request.current) return request.current

    const currentGeneration = generation.current
    setIsLoading(true)
    setHasError(false)
    const pending = loadTracking()
      .then(function storeTrackingRules({ items }) {
        if (generation.current === currentGeneration) setRules(items)
      })
      .catch(function handleTrackingLoadError() {
        if (generation.current === currentGeneration) setHasError(true)
      })
      .finally(function finishTrackingLoad() {
        if (generation.current === currentGeneration) setIsLoading(false)
        if (request.current === pending) request.current = null
      })
    request.current = pending
    return pending
  }, [status])

  const applyRule = useCallback(function applyRule(rule: TrackingRule) {
    generation.current += 1
    request.current = null
    setIsLoading(false)
    setRules((current) => current.some((item) => item.id === rule.id)
      ? current.map((item) => item.id === rule.id ? rule : item)
      : [...current, rule])
  }, [])

  const removeRule = useCallback(function removeRule(id: number) {
    generation.current += 1
    request.current = null
    setIsLoading(false)
    setRules((current) => current.filter((item) => item.id !== id))
  }, [])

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

  const value = useMemo<TrackingStateValue>(function createTrackingState() {
    const productRules = new Map<number, TrackingRule>()
    const trackedProductIds = new Set<number>()
    for (const rule of rules) {
      if (rule.product_id === null) continue
      productRules.set(rule.product_id, rule)
      if (rule.is_active) trackedProductIds.add(rule.product_id)
    }
    return { rules, isLoading, hasError, trackedProductIds, productRules, applyRule, removeRule }
  }, [applyRule, hasError, isLoading, removeRule, rules])

  return <TrackingStateContext.Provider value={value}>{children}</TrackingStateContext.Provider>
}

export function useTrackingState() {
  const context = useContext(TrackingStateContext)
  if (!context) throw new Error("useTrackingState must be used within TrackingStateProvider")
  return context
}
