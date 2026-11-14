import { useEffect, useRef } from "react"
import { getTelegramBackButton, sendVkBridgeCommand } from "../services/helpers"
import { getPlatform } from "../services/platform"

// Один стек нужен, чтобы нажатие Telegram закрывало только верхнее окно.
const backHandlers: Array<{ current: () => void }> = []

// SDK Telegram вызывает только последний зарегистрированный обработчик.
function handleTelegramBack() {
  backHandlers.at(-1)?.current()
}

// VK Android возвращается через Router history; SDK здесь настраивает только свайп.
function syncPlatformBack() {
  if (getPlatform() === "vk") {
    void sendVkBridgeCommand("VKWebAppSetSwipeSettings", { history: backHandlers.length === 0 })
    return
  }
  const button = getTelegramBackButton()
  if (!button) return
  button.offClick(handleTelegramBack)
  if (backHandlers.length) {
    button.show()
    button.onClick(handleTelegramBack)
  } else {
    button.hide()
  }
}

// Общая точка подключения возврата: Telegram callback и маршрутные окна VK.
export function useTelegramBackButton(isVisible: boolean, onBack: () => void) {
  // Сохраняет новое действие без переподписки и перестановки окон в стеке.
  const onBackRef = useRef(onBack)
  useEffect(function keepLatestBackHandler() {
    onBackRef.current = onBack
  }, [onBack])

  useEffect(function registerBackHandler() {
    if (!isVisible) return
    backHandlers.push(onBackRef)
    syncPlatformBack()
    return function releaseBackHandler() {
      const index = backHandlers.indexOf(onBackRef)
      if (index >= 0) backHandlers.splice(index, 1)
      syncPlatformBack()
    }
  }, [isVisible])

  return Boolean(getTelegramBackButton()) || getPlatform() === "vk"
}
