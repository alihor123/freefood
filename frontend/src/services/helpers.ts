import copy from "copy-to-clipboard"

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
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp }
  }
}

function webApp() {
  return window.Telegram?.WebApp
}
const browserTestMode = import.meta.env.DEV && import.meta.env.VITE_BROWSER_TEST_MODE === "true"

// Запоминаем параметры запуска, пока SDK или роутер не изменили адрес.
const launchInitData = (function getLaunchInitData() {
  try {
    return new URLSearchParams(window.location.hash.slice(1)).get("tgWebAppData") ?? undefined
  }
  catch {
    return undefined
  }
})()

const launchSource = new URLSearchParams(window.location.search).get("src") ?? undefined

export function getLaunchSource() {
  return launchSource
}

export function getTelegramInitData(): string | undefined {
  const genuineInitData = webApp()?.initData || launchInitData
  if (genuineInitData) return genuineInitData
  if (browserTestMode) return import.meta.env.VITE_TEST_INIT_DATA || undefined
  return undefined
}

// Отделяет настоящий WebApp от браузерного тестового режима.
// Тестовый initData не включает нативные функции Telegram в браузере.
export function isTelegramWebApp(): boolean {
  return Boolean(webApp()?.initData)
}

export function getTelegramBackButton(): BackButton | null {
  return isTelegramWebApp() ? webApp()?.BackButton ?? null : null
}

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

export function onDesktopEnterSubmit(event: EnterSubmitEvent, onSubmit: () => void) {
  if (getTelegramDevice() !== "desktop") return
  if (event.key !== "Enter" || event.shiftKey) return

  event.preventDefault()
  onSubmit()
}

export function hapticImpact(style: HapticImpact = "light") {
  if (isTelegramWebApp()) webApp()?.HapticFeedback?.impactOccurred?.(style)
}

export function hapticNotification(type: HapticNotification) {
  if (isTelegramWebApp()) webApp()?.HapticFeedback?.notificationOccurred?.(type)
}

export function hapticSelection() {
  if (isTelegramWebApp()) webApp()?.HapticFeedback?.selectionChanged?.()
}

export function showTelegramAlert(message: string) {
  const app = webApp()
  if (!browserTestMode && isTelegramWebApp() && app?.showAlert) {
    app.showAlert(message)
    return
  }

  window.alert(message)
}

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

export function telegramWebAppReady() {
  webApp()?.ready?.()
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
