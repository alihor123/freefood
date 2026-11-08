import { useTelegramBackButton } from "../../hooks/useTelegramBackButton"

type TelegramBackButtonControllerProps = {
  onBack: () => void
}

// Подключает Telegram BackButton на время показа родительского окна.
export default function TelegramBackButtonController({
  onBack,
}: TelegramBackButtonControllerProps) {
  useTelegramBackButton(true, onBack)

  return null
}
