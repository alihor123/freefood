import { createContext, useCallback, useContext, useEffect, useRef, useState, type PropsWithChildren } from "react"
import { z } from "zod"
import { Api } from "../services/api"
import { citySchema } from "../services/authSchema"
import { parseApiResponse } from "../services/response"
import { useAuth } from "./AuthContext"

const statusSchema = z.object({ city: citySchema, status: z.enum(["loading", "ready", "failed"]) })
type City = z.infer<typeof citySchema>
type CityStatus = z.infer<typeof statusSchema>
type CityContextValue = {
  city: City | null
  status: CityStatus["status"]
  cities: City[] | null
  citiesError: boolean
  pickerOpen: boolean
  setPickerOpen: (open: boolean) => void
  loadCities: () => Promise<void>
  selectCity: (id: number) => Promise<void>
}

const CityContext = createContext<CityContextValue | null>(null)

// Хранит выбор города, справочник и состояние первой загрузки.
export function CityProvider({ children }: PropsWithChildren) {
  const { status: authStatus, user } = useAuth()
  const [current, setCurrent] = useState<CityStatus | null>(null)
  const [statusFailed, setStatusFailed] = useState(false)
  const [cities, setCities] = useState<City[] | null>(null)
  const [citiesError, setCitiesError] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  // Не позволяет старой проверке статуса перезаписать новый город.
  const statusRequest = useRef<AbortController | null>(null)
  const selectionPending = useRef(false)
  const listPending = useRef(false)
  const status = statusFailed ? "failed" : current?.status ?? "loading"

  // Проверяет готовность каталога после входа и во время первой загрузки.
  useEffect(function checkCatalogStatus() {
    if (authStatus !== "authenticated" || status !== "loading") return

    async function refreshStatus() {
      if (selectionPending.current || statusRequest.current) return
      const controller = new AbortController()
      statusRequest.current = controller
      try {
        const response = await Api.fetchGet("/api/cities/current/status", {}, false, true, controller.signal, false)
        const result = await parseApiResponse(response, statusSchema)
        if (!controller.signal.aborted) setCurrent(result)
      }
      catch {
        if (!controller.signal.aborted) setStatusFailed(true)
      }
      finally {
        if (statusRequest.current === controller) statusRequest.current = null
      }
    }

    void refreshStatus()
    const timer = window.setInterval(refreshStatus, 3000)
    return function stopChecking() {
      window.clearInterval(timer)
      statusRequest.current?.abort()
      statusRequest.current = null
    }
  }, [authStatus, status])

  // После временного сбоя снова проверяет каталог при восстановлении сети.
  useEffect(function retryCatalogStatusOnReconnect() {
    if (!statusFailed) return
    function retryStatus() {
      if (document.visibilityState === "visible") setStatusFailed(false)
    }
    window.addEventListener("online", retryStatus)
    document.addEventListener("visibilitychange", retryStatus)
    return function stopWatchingConnection() {
      window.removeEventListener("online", retryStatus)
      document.removeEventListener("visibilitychange", retryStatus)
    }
  }, [statusFailed])

  // Запрашивает справочник при первом открытии шторки.
  const loadCities = useCallback(async function loadCities() {
    if (cities !== null || listPending.current) return
    listPending.current = true
    setCitiesError(false)
    try {
      const response = await Api.fetchGet("/api/cities", {}, false, true, undefined, false)
      setCities(await parseApiResponse(response, z.array(citySchema)))
    }
    catch {
      setCitiesError(true)
    }
    finally {
      listPending.current = false
    }
  }, [cities])

  // Сохраняет город и переключает каталог после ответа сервера.
  async function selectCity(id: number) {
    selectionPending.current = true
    statusRequest.current?.abort()
    statusRequest.current = null
    try {
      const response = await Api.fetchPost("/api/cities/select", { city_id: id })
      const result = await parseApiResponse(response, statusSchema)
      setStatusFailed(false)
      setCurrent(result)
      setPickerOpen(false)
    }
    finally {
      selectionPending.current = false
    }
  }

  return (
    <CityContext.Provider value={{
      city: current?.city ?? user?.city ?? null,
      status, cities, citiesError, pickerOpen, setPickerOpen, loadCities, selectCity
    }}>
      {children}
    </CityContext.Provider>
  )
}

// Возвращает общий выбор города для каталога и профиля.
export function useCity() {
  const value = useContext(CityContext)
  if (!value) throw new Error("useCity должен использоваться внутри CityProvider")
  return value
}
