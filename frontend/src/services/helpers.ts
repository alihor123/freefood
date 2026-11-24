import bridge from "@vkontakte/vk-bridge"
import { getPlatform, getTelegramLaunchData } from "./platform"

type BackButton = {
  show: () => void
  hide: () => void
  onClick: (handler: () => void) => void
  offClick: (handler: () => void) => void
}

type TelegramWebApp = {
  initData?: string
  BackButton?: BackButton
  ready?: () => void
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp }
    telegramLaunchInitData?: string | null
  }
}

// Возвращает доступный SDK Telegram в текущем окне.
function webApp() {
  return window.Telegram?.WebApp
}
const browserTestMode = import.meta.env.DEV && import.meta.env.VITE_BROWSER_TEST_MODE === "true"

// Возвращает данные авторизации Telegram или тестовое значение браузера.
export function getTelegramInitData(): string | undefined {
  const genuineInitData = getTelegramLaunchData()
  if (genuineInitData) return genuineInitData
  if (browserTestMode) return import.meta.env.VITE_TEST_INIT_DATA || undefined
  return undefined
}

// Отделяет настоящий WebApp от браузерного тестового режима.
// Тестовый initData не включает нативные функции Telegram в браузере.
export function isTelegramWebApp(): boolean {
  return Boolean(webApp()?.initData)
}

// Возвращает системную кнопку «Назад» только внутри Telegram.
export function getTelegramBackButton(): BackButton | null {
  return isTelegramWebApp() ? webApp()?.BackButton ?? null : null
}

// Сообщает Telegram, что интерфейс приложения готов.
export function telegramWebAppReady() {
  webApp()?.ready?.()
}

// Отправляет команду VK Bridge и преобразует отказ SDK в false.
export async function sendVkBridgeCommand(method: string, params: Record<string, unknown> = {}) {
  try {
    await (bridge.send as (command: string, options: Record<string, unknown>) => Promise<unknown>)(method, params)
    return true
  } catch {
    return false
  }
}

// Сообщает VK Mini Apps о готовности интерфейса.
export async function vkWebAppReady() {
  if (getPlatform() === "vk") await sendVkBridgeCommand("VKWebAppInit")
}

// Спрашивает разрешение VK на сообщения при входе или включении уведомлений.
export async function requestVkMessagesPermission(groupId: number | null | undefined): Promise<boolean> {
  if (getPlatform() !== "vk") return true
  if (!groupId) return false
  try {
    const result = await bridge.send("VKWebAppAllowMessagesFromGroup", { group_id: groupId })
    return result.result === true
  } catch {
    return false
  }
}

// Даёт скрипту Telegram время загрузиться до вызова ready().
export function waitForTelegram(timeoutMs = 1500): Promise<void> {
  if (webApp()) return Promise.resolve()
  return new Promise((resolve) => {
    const startedAt = Date.now()
    const intervalId = window.setInterval(() => {
      if (webApp() || Date.now() - startedAt >= timeoutMs) {
        window.clearInterval(intervalId)
        resolve()
      }
    }, 50)
  })
}
