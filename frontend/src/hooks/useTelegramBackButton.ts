import { useEffect, useRef } from "react"
import { isTelegramWebApp } from "../services/telegram"

export function useTelegramBackButton(isVisible: boolean, onBack: () => void): boolean {
  const backButton = isTelegramWebApp() ? window.Telegram?.WebApp?.BackButton : undefined
  const onBackRef = useRef(onBack)

  // Свежий колбэк без повторного скрытия и показа кнопки.
  useEffect(() => {
    onBackRef.current = onBack
  }, [onBack])

  useEffect(() => {
    if (!backButton || !isVisible) return

    const handleBack = () => onBackRef.current()
    backButton.show()
    backButton.onClick(handleBack)
    return () => {
      backButton.offClick(handleBack)
      backButton.hide()
    }
  }, [backButton, isVisible])

  return Boolean(backButton)
}
