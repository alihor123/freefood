import { useEffect, useRef } from "react"
import { isTelegramWebApp } from "../services/helpers"

export function useTelegramBackButton(isVisible: boolean, onBack: () => void): boolean {
  const backButton = isTelegramWebApp() ? window.Telegram?.WebApp?.BackButton : undefined
  const onBackRef = useRef(onBack)

  // Свежий колбэк без повторного скрытия и показа кнопки.
  useEffect(function keepLatestBackHandler() {
    onBackRef.current = onBack
  }, [onBack])

  useEffect(function syncTelegramBackButton() {
    if (!backButton || !isVisible) return

    function handleBack() {
      onBackRef.current()
    }

    backButton.show()
    backButton.onClick(handleBack)
    return () => {
      backButton.offClick(handleBack)
      backButton.hide()
    }
  }, [backButton, isVisible])

  return Boolean(backButton)
}
