import { useEffect, useRef } from "react"
import { getTelegramBackButton, sendVkBridgeCommand } from "../services/helpers"
import { getPlatform } from "../services/platform"

// Синхронизирует видимость и обработчик Telegram BackButton.
export function useTelegramBackButton(isVisible: boolean, onBack: () => void) {
  const hasTelegramBackButton = Boolean(getTelegramBackButton())
  const isVkMiniApp = getPlatform() === "vk"

  // Держим актуальный onBack в ref, чтобы кнопка не скрывалась при каждом рендере.
  const onBackRef = useRef(onBack)
  // Сохраняет актуальное действие без переподписки кнопки.
  useEffect(function keepLatestBackHandler() {
    onBackRef.current = onBack
  }, [onBack])

  // Показывает кнопку и снимает обработчик при скрытии.
  useEffect(function syncTelegramBackButton() {
    if (isVkMiniApp) {
      void sendVkBridgeCommand("VKWebAppSetSwipeSettings", { history: !isVisible })
      return function releaseVkBackHandler() {
        void sendVkBridgeCommand("VKWebAppSetSwipeSettings", { history: true })
      }
    }
    const backButton = getTelegramBackButton()
    if (!backButton) return

    if (!isVisible) {
      backButton.hide()
      return
    }

    // Вызывает последний переданный обработчик возврата.
    function handleBack() {
      onBackRef.current()
    }

    backButton.show()
    backButton.onClick(handleBack)

    // Освобождает системную кнопку при уходе со слоя.
    return function releaseTelegramBackButton() {
      backButton.offClick(handleBack)
      backButton.hide()
    }
  }, [hasTelegramBackButton, isVkMiniApp, isVisible])

  return hasTelegramBackButton || isVkMiniApp
}
