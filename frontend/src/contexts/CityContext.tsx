import { createContext, useContext, useEffect, useRef, useState, type PropsWithChildren } from "react"
import { z } from "zod"
import { Api } from "../services/api"
import { citySchema } from "../services/authSchema"
import { parseApiResponse } from "../services/response"
import { useAuth } from "./AuthContext"
import { useRouteSheet } from "../hooks/useRouteSheet"

const statusSchema = z.object({
  city: citySchema,
  status: z.enum(["loading", "ready", "failed"]),
  catalog_scan_all_locations: z.boolean().default(false)
})
type City = z.infer<typeof citySchema>
type CityStatus = z.infer<typeof statusSchema>
type CityContextValue = {
  city: City | null
  catalogScanAllLocations: boolean
  status: CityStatus["status"]
  pickerOpen: boolean
  setPickerOpen: (open: boolean) => void
  closePicker: () => void
  favoritesOpen: boolean
  setFavoritesOpen: (open: boolean) => void
  closeFavorites: () => void
  favoritesVersion: number
  refreshFavorites: () => void
  selectCity: (id: number) => Promise<void>
}

const CityContext = createContext<CityContextValue | null>(null)

// Хранит выбор города, справочник и состояние первой загрузки.
export function CityProvider({ children }: PropsWithChildren) {
  const { status: authStatus, user } = useAuth()
  const [current, setCurrent] = useState<CityStatus | null>(null)
  const [statusFailed, setStatusFailed] = useState(false)
  const citySheet = useRouteSheet("city")
  const favoritesSheet = useRouteSheet("favorites")
  const [favoritesVersion, setFavoritesVersion] = useState(0)
  // Не позволяет старой проверке статуса перезаписать новый город.
  const nextStatusRequestId = useRef(0)
  const statusRequest = useRef<number | null>(null)
  const selectionPending = useRef(false)
  const status = statusFailed ? "failed" : current?.status ?? "loading"

  // Проверяет готовность каталога после входа и во время первой загрузки.
  useEffect(function checkCatalogStatus() {
    if (authStatus !== "authenticated" || status !== "loading") return

    async function refreshStatus() {
      if (selectionPending.current || statusRequest.current) return
      const requestId = ++nextStatusRequestId.current
      statusRequest.current = requestId
      try {
        const response = await Api.fetchGet("/api/cities/current/status", {}, false, true, false)
        const result = await parseApiResponse(response, statusSchema)
        if (statusRequest.current === requestId) setCurrent(result)
      }
      catch {
        if (statusRequest.current === requestId) setStatusFailed(true)
      }
      finally {
        if (statusRequest.current === requestId) statusRequest.current = null
      }
    }

    void refreshStatus()
    const timer = window.setInterval(refreshStatus, 3000)
    return function stopChecking() {
      window.clearInterval(timer)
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

  // Сохраняет город и переключает каталог после ответа сервера.
  async function selectCity(id: number) {
    selectionPending.current = true
    statusRequest.current = null
    try {
      const response = await Api.fetchPost("/api/cities/select", { city_id: id })
      const result = await parseApiResponse(response, statusSchema)
      setStatusFailed(false)
      setCurrent(result)
      citySheet.close()
    }
    finally {
      selectionPending.current = false
    }
  }

  // Сбрасывает данные каталога и отслеживаний после изменения магазинов.
  function refreshFavorites() {
    setFavoritesVersion((version) => version + 1)
  }

  return (
    <CityContext.Provider value={{
      city: current?.city ?? user?.city ?? null,
      catalogScanAllLocations: current?.catalog_scan_all_locations ?? false,
      status,
      pickerOpen: citySheet.open,
      setPickerOpen: (open) => open ? citySheet.setOpen(true) : citySheet.close(),
      closePicker: citySheet.close,
      favoritesOpen: favoritesSheet.open,
      setFavoritesOpen: (open) => open ? favoritesSheet.setOpen(true) : favoritesSheet.close(),
      closeFavorites: favoritesSheet.close,
      favoritesVersion, refreshFavorites, selectCity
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
