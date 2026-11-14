import copy from "copy-to-clipboard"
import bridge from "@vkontakte/vk-bridge"
import { getPlatform, getTelegramLaunchData } from "./platform"

export type TelegramDevice = "ios" | "android" | "desktop" | "unknown"
export type HapticImpact = "light" | "medium" | "heavy" | "rigid" | "soft"
export type HapticNotification = "success" | "error" | "warning"

type BackButton = {
  show: () => void
  hide: () => void
  onClick: (handler: () => void) => void
  offClick: (handler: () => void) => void
}

type TelegramWebApp = {
  initData?: string
  platform?: string
  BackButton?: BackButton
  HapticFeedback?: {
    impactOccurred?: (style: HapticImpact) => void
    notificationOccurred?: (type: HapticNotification) => void
    selectionChanged?: () => void
  }
  ready?: () => void
  showAlert?: (message: string, callback?: () => void) => void
  downloadFile?: (options: {
    url: string
    file_name: string
  }, callback?: (accepted: boolean) => void) => void
  openLink?: (url: string) => void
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

const launchSource = new URLSearchParams(window.location.search).get("src") ?? undefined

// Читает источник, с которого пользователь открыл приложение.
export function getLaunchSource() {
  return launchSource
}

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

// Определяет тип устройства по платформе Telegram.
export function getTelegramDevice(): TelegramDevice {
  if (!isTelegramWebApp()) return "unknown"

  const platform = webApp()?.platform?.toLowerCase() ?? ""
  if (platform.includes("ios")) return "ios"
  if (platform.includes("android")) return "android"
  if (["macos", "tdesktop", "desktop", "web"].some((name) => platform.includes(name))) return "desktop"
  return "unknown"
}

type EnterSubmitEvent = {
  key: string
  shiftKey: boolean
  preventDefault: () => void
}

// Отправляет форму по Enter на компьютере, оставляя Shift+Enter для переноса строки.
export function onDesktopEnterSubmit(event: EnterSubmitEvent, onSubmit: () => void) {
  if (getTelegramDevice() !== "desktop") return
  if (event.key !== "Enter" || event.shiftKey) return

  event.preventDefault()
  onSubmit()
}

// Запускает тактильный отклик выбранной интенсивности.
export function hapticImpact(style: HapticImpact = "light") {
  if (getPlatform() === "vk") {
    void sendVkBridgeCommand("VKWebAppTapticImpactOccurred", { style })
    return
  }
  if (isTelegramWebApp()) webApp()?.HapticFeedback?.impactOccurred?.(style)
}

// Запускает тактильный отклик для результата действия.
export function hapticNotification(type: HapticNotification) {
  if (getPlatform() === "vk") {
    void sendVkBridgeCommand("VKWebAppTapticNotificationOccurred", { type })
    return
  }
  if (isTelegramWebApp()) webApp()?.HapticFeedback?.notificationOccurred?.(type)
}

// Уведомляет Telegram об изменении выбранного элемента.
export function hapticSelection() {
  if (getPlatform() === "vk") {
    void sendVkBridgeCommand("VKWebAppTapticSelectionChanged")
    return
  }
  if (isTelegramWebApp()) webApp()?.HapticFeedback?.selectionChanged?.()
}

// Показывает сообщение через Telegram или браузер.
export function showTelegramAlert(message: string) {
  const app = webApp()
  if (!browserTestMode && isTelegramWebApp() && app?.showAlert) {
    app.showAlert(message)
    return
  }

  window.alert(message)
}

// Копирует текст через Clipboard API с запасным способом для WebView.
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  }
  catch {
    // Telegram WebView может отклонить запись через Clipboard API.
    return copy(text)
  }
}

// Проверяет поддержку обоих способов загрузки до показа действия пользователю.
export function canDownloadFile(): boolean {
  if (isTelegramWebApp() && typeof webApp()?.downloadFile === "function") return true
  return typeof HTMLAnchorElement !== "undefined" && "download" in HTMLAnchorElement.prototype
}

// Использует загрузчик Telegram, а в обычном браузере временную ссылку.
export function downloadFile(url: string, fileName: string) {
  const absoluteUrl = new URL(url, window.location.origin).href
  const app = webApp()
  if (isTelegramWebApp() && app?.downloadFile) {
    app.downloadFile({ url: absoluteUrl, file_name: fileName })
    return
  }

  const link = document.createElement("a")
  link.href = absoluteUrl
  link.download = fileName
  document.body.appendChild(link)
  link.click()
  link.remove()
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

// Спрашивает разрешение VK на сообщения только после явного включения уведомлений.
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

// Открывает внешнюю ссылку через активную Mini App платформу.
export async function openPlatformLink(url: string) {
  if (getPlatform() === "vk") {
    if (!await sendVkBridgeCommand("VKWebAppOpenLink", { link: url })) window.open(url, "_blank", "noopener")
    return
  }
  if (isTelegramWebApp()) {
    webApp()?.openLink?.(url)
    return
  }
  window.open(url, "_blank", "noopener")
}

// Закрывает VK Mini App, если текущий экран должен выйти из приложения.
export async function closePlatformApp() {
  if (getPlatform() === "vk") await sendVkBridgeCommand("VKWebAppClose", { status: "success" })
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
