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

// Возвращает initData Telegram из SDK или сохранённой строки запуска.
export function getTelegramLaunchData() {
  return window.Telegram?.WebApp?.initData || telegramLaunchData || window.telegramLaunchInitData || undefined
}

// Переносит fragment-ссылки VK в путь, который понимает React Router.
export function normalizeLaunchRoute() {
  const route = window.location.hash.match(/^#(\/[^?]*)(\?.*)?$/)
  if (!route) return
  const query = new URLSearchParams(route[2] ?? "")
  for (const [key, value] of vkLaunchParams) query.set(key, value)
  const search = query.toString()
  window.history.replaceState(null, "", `${route[1]}${search ? `?${search}` : ""}`)
}
