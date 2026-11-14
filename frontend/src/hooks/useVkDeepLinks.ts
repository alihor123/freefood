import { useEffect, useLayoutEffect, useRef } from "react"
import { useLocation, useNavigate } from "react-router-dom"
import bridge from "@vkontakte/vk-bridge"
import {
  getPlatform,
  getVkLaunchParams,
  getVkRouteFromLocation,
} from "../services/platform"

type BridgeEvent = Parameters<Parameters<typeof bridge.subscribe>[0]>[0]

// Сравнивает маршруты без подписанных параметров запуска.
function routeKey(pathname: string, search: string, hash: string) {
  const route = new URL(`${pathname}${search}${hash}`, window.location.origin)
  for (const key of [...route.searchParams.keys()]) {
    if (key.startsWith("vk_") || key === "sign") route.searchParams.delete(key)
  }
  return `${route.pathname}${route.search}${route.hash}`
}

// Приводит путь VK к формату адреса React Router.
function normalizedRouteKey(value: string) {
  const route = new URL(value, window.location.origin)
  return routeKey(route.pathname, route.search, route.hash)
}

// Возвращает маршрут с исходными параметрами VK для перезагрузки приложения.
function routeWithLaunchParams(value: string) {
  const route = new URL(value, window.location.origin)
  const launchParams = new URLSearchParams(getVkLaunchParams())
  for (const [key, parameter] of launchParams) {
    route.searchParams.set(key, parameter)
  }
  return `${route.pathname}${route.search}${route.hash}`
}

// Синхронизирует VK-фрагменты с React Router без повторной отправки входящих маршрутов.
export function useVkDeepLinks() {
  const location = useLocation()
  const navigate = useNavigate()
  const currentRoute = routeKey(location.pathname, location.search, location.hash)
  const browserRoute = `${location.pathname}${location.search}${location.hash}`
  // Не отправляет полученный от VK маршрут обратно в тот же канал.
  const syncedRoute = useRef(currentRoute)
  // Не даёт стартовому событию VK заменить холодную ссылку на корень.
  const preserveInitialTarget = useRef(currentRoute !== "/" && currentRoute !== "/register")

  useLayoutEffect(function listenVkDeepLinks() {
    if (getPlatform() !== "vk") return

    function navigateToVkRoute(value: string) {
      const incomingRoute = getVkRouteFromLocation(value)
      const route = incomingRoute ? normalizedRouteKey(incomingRoute) : null
      if (!route || route === syncedRoute.current) return
      if (preserveInitialTarget.current && route === "/") return
      preserveInitialTarget.current = false
      syncedRoute.current = route
      navigate(routeWithLaunchParams(route), { replace: true })
    }

    function handleBridgeEvent(event: BridgeEvent) {
      if (event.detail.type !== "VKWebAppChangeFragment") return
      const data = event.detail.data as { location?: unknown }
      if (typeof data.location === "string") navigateToVkRoute(data.location)
    }

    function handleHashChange() {
      navigateToVkRoute(window.location.hash)
    }

    bridge.subscribe(handleBridgeEvent)
    window.addEventListener("hashchange", handleHashChange)
    return function stopVkDeepLinks() {
      bridge.unsubscribe(handleBridgeEvent)
      window.removeEventListener("hashchange", handleHashChange)
    }
  }, [navigate])

  useEffect(function syncRouterRouteToVk() {
    if (getPlatform() !== "vk") return

    const launchParams = new URLSearchParams(getVkLaunchParams())
    const currentParams = new URLSearchParams(location.search)
    const isMissingLaunchParam = [...launchParams].some(
      ([key, value]) => currentParams.get(key) !== value,
    )
    if (isMissingLaunchParam) {
      navigate(routeWithLaunchParams(currentRoute), {
        replace: true,
        state: location.state,
      })
    }
    if (syncedRoute.current === currentRoute) return

    preserveInitialTarget.current = false
    syncedRoute.current = currentRoute
    async function syncRoute() {
      try {
        await bridge.send("VKWebAppSetLocation", {
          location: currentRoute,
          replace_state: true,
        })
      } catch {
        // Навигация в приложении остаётся рабочей, даже если VK не обновил fragment.
      }
    }
    void syncRoute()
  }, [browserRoute, currentRoute, location.search, location.state, navigate])
}
