export type Platform = "telegram" | "vk" | "browser"

// Сохраняет параметры запуска до того, как маршрутизатор разберёт адрес.
const launchQuery = new URLSearchParams(window.location.search)
const launchHash = new URLSearchParams(window.location.hash.split("?")[1] ?? "")
const vkLaunchParams = new URLSearchParams()
for (const [key, value] of [...launchQuery, ...launchHash]) {
  if (key.startsWith("vk_") || key === "sign") vkLaunchParams.set(key, value)
}
const telegramLaunchData = launchQuery.get("tgWebAppData")
  ?? launchHash.get("tgWebAppData")
  ?? undefined
const hasTelegramLaunch = Boolean(window.Telegram?.WebApp?.initData || telegramLaunchData || window.telegramLaunchInitData)
const hasVkLaunch = vkLaunchParams.has("vk_user_id") && vkLaunchParams.has("sign")

// Определяет платформу только по параметрам запуска или SDK.
export function getPlatform(): Platform {
  if (hasTelegramLaunch) return "telegram"
  if (hasVkLaunch) return "vk"
  return "browser"
}

// Возвращает подписанные данные запуска VK без тестовых значений.
export function getVkLaunchParams() {
  return vkLaunchParams.toString()
}

// Возвращает внутренний маршрут из VK-фрагмента, не принимая внешние URL.
export function getVkRouteFromLocation(value: string): string | null {
  let fragment = value.trim()
  if (!fragment) return null
  if (fragment.startsWith("#")) fragment = fragment.slice(1)

  if (!fragment.startsWith("/")) {
    const params = new URLSearchParams(fragment)
    const openAppRoute = params.get("open_app")
    if (openAppRoute) fragment = openAppRoute
  }

  if (!fragment.startsWith("/")) return null
  try {
    const route = new URL(fragment, window.location.origin)
    if (route.origin !== window.location.origin) return null
    return `${route.pathname}${route.search}${route.hash}`
  } catch {
    return null
  }
}

// Возвращает initData Telegram из SDK или сохранённой строки запуска.
export function getTelegramLaunchData() {
  return window.Telegram?.WebApp?.initData || telegramLaunchData || window.telegramLaunchInitData || undefined
}

// Переносит fragment-ссылки VK в путь, который понимает React Router.
export function normalizeLaunchRoute() {
  if (!hasVkLaunch) return
  const route = getVkRouteFromLocation(window.location.hash)
  if (!route) return
  const parsedRoute = new URL(route, window.location.origin)
  const query = new URLSearchParams(parsedRoute.search)
  for (const [key, value] of vkLaunchParams) query.set(key, value)
  const currentQuery = new URLSearchParams(window.location.search)
  for (const [key, value] of currentQuery) {
    if (!query.has(key)) query.set(key, value)
  }
  const search = query.toString()
  window.history.replaceState(
    null,
    "",
    `${parsedRoute.pathname}${search ? `?${search}` : ""}${parsedRoute.hash}`,
  )
}
