import { useEffect } from "react"
import bridge from "@vkontakte/vk-bridge"
import { vkWebAppReady } from "../services/helpers"
import { getPlatform } from "../services/platform"

type Insets = {
  top: number
  right: number
  bottom: number
  left: number
}

type PlatformBridgeEvent = Parameters<Parameters<typeof bridge.subscribe>[0]>[0]

// Синхронизирует высоту видимой области и системные отступы VK с CSS.
export function usePlatformViewport() {
  useEffect(function updatePlatformViewport() {
    const root = document.documentElement
    const viewport = window.visualViewport

    // Обновляет высоту отдельно от safe area, в том числе при открытии клавиатуры.
    function updateViewportHeight() {
      root.style.setProperty("--app-viewport-height", `${viewport?.height ?? window.innerHeight}px`)
    }

    // Применяет только числовые отступы VK; CSS объединит их с системным env().
    function updateInsets(insets?: Insets) {
      if (!insets) return
      root.style.setProperty("--vk-safe-area-top", `${insets.top}px`)
      root.style.setProperty("--vk-safe-area-right", `${insets.right}px`)
      root.style.setProperty("--vk-safe-area-bottom", `${insets.bottom}px`)
      root.style.setProperty("--vk-safe-area-left", `${insets.left}px`)
    }

    updateViewportHeight()
    viewport?.addEventListener("resize", updateViewportHeight)
    viewport?.addEventListener("scroll", updateViewportHeight)
    window.addEventListener("resize", updateViewportHeight)

    if (getPlatform() === "vk") {
      function handleVkConfig(event: PlatformBridgeEvent) {
        const data = event.detail.data as { insets?: Insets }
        if (event.detail.type === "VKWebAppUpdateConfig" || event.detail.type === "VKWebAppGetConfigResult") {
          updateInsets(data.insets)
        }
        if (event.detail.type === "VKWebAppUpdateInsets") {
          updateInsets(data.insets)
        }
      }

      bridge.subscribe(handleVkConfig)

      // Запрашивает конфигурацию после VKWebAppInit и получает последующие изменения.
      async function loadVkConfig() {
        try {
          await vkWebAppReady()
          await bridge.send("VKWebAppGetConfig")
        } catch {
          // Не блокирует работу приложения, если хост не вернул конфигурацию.
        }
      }
      void loadVkConfig()

      return function stopVkViewportUpdates() {
        bridge.unsubscribe(handleVkConfig)
        viewport?.removeEventListener("resize", updateViewportHeight)
        viewport?.removeEventListener("scroll", updateViewportHeight)
        window.removeEventListener("resize", updateViewportHeight)
        root.style.removeProperty("--app-viewport-height")
        root.style.removeProperty("--vk-safe-area-top")
        root.style.removeProperty("--vk-safe-area-right")
        root.style.removeProperty("--vk-safe-area-bottom")
        root.style.removeProperty("--vk-safe-area-left")
      }
    }

    return function stopViewportUpdates() {
      viewport?.removeEventListener("resize", updateViewportHeight)
      viewport?.removeEventListener("scroll", updateViewportHeight)
      window.removeEventListener("resize", updateViewportHeight)
      root.style.removeProperty("--app-viewport-height")
    }
  }, [])
}
