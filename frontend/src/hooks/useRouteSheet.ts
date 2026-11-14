import { useEffect, useRef } from "react"
import { useLocation, useNavigate } from "react-router-dom"

type SheetLocation = {
  search: string
  state: unknown
}

// Убирает окно и вложенные окна, сохраняя остальные параметры и фоновый маршрут.
export function stripRouteSheet<T extends SheetLocation>(location: T, name: string): T {
  const params = new URLSearchParams(location.search)
  const sheets = params.getAll("sheet")
  const index = sheets.indexOf(name)
  if (index < 0) return location
  params.delete("sheet")
  for (const sheet of sheets.slice(0, index)) params.append("sheet", sheet)
  const state = { ...(location.state as Record<string, unknown> | null) }
  delete state.routeSheet
  const search = params.toString()
  return { ...location, search: search ? `?${search}` : "", state }
}

// Хранит открытие шторки в Router: Android Back и кнопка Telegram закрывают один слой.
export function useRouteSheet(name: string) {
  const location = useLocation()
  const navigate = useNavigate()
  const open = new URLSearchParams(location.search).getAll("sheet").includes(name)
  // Не допускает двойного возврата, пока Router ещё обрабатывает закрытие.
  const closing = useRef(false)

  useEffect(function resetClosing() {
    closing.current = false
  }, [location.key])

  // Добавляет шаг при открытии, а при прямом входе закрывает окно через replace.
  function setOpen(value: boolean | ((previous: boolean) => boolean)) {
    const next = typeof value === "function" ? value(open) : value
    if (next === open || closing.current) return
    if (next) {
      const params = new URLSearchParams(location.search)
      params.append("sheet", name)
      navigate({ pathname: location.pathname, search: `?${params}`, hash: location.hash }, {
        state: { ...location.state, routeSheet: name }
      })
      return
    }
    closing.current = true
    if (location.state?.routeSheet === name && window.history.state?.idx > 0) {
      navigate(-1)
    } else {
      const cleared = stripRouteSheet(location, name)
      navigate({ pathname: cleared.pathname, search: cleared.search, hash: cleared.hash }, {
        replace: true, state: cleared.state
      })
    }
  }

  // Подходит для общей кнопки закрытия и Telegram BackButton.
  function close() {
    setOpen(false)
  }

  return { open, setOpen, close }
}
