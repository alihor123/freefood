import { useEffect, useRef } from "react"
import { getTelegramBackButton } from "../services/helpers"

export function useTelegramBackButton(isVisible: boolean, onBack: () => void) {
  const hasTelegramBackButton = Boolean(getTelegramBackButton())

  // Держим актуальный onBack в ref, чтобы кнопка не скрывалась при каждом рендере.
  const onBackRef = useRef(onBack)
  useEffect(function keepLatestBackHandler() {
    onBackRef.current = onBack
  }, [onBack])

  useEffect(function syncTelegramBackButton() {
    const backButton = getTelegramBackButton()
    if (!backButton) return

    if (!isVisible) {
      backButton.hide()
      return
    }

    function handleBack() {
      onBackRef.current()
    }

    backButton.show()
    backButton.onClick(handleBack)

    return () => {
      backButton.offClick(handleBack)
      backButton.hide()
    }
  }, [hasTelegramBackButton, isVisible])

  return hasTelegramBackButton
}
