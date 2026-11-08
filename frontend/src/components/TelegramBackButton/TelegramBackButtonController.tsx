import { useTelegramBackButton } from "../../hooks/useTelegramBackButton"

type TelegramBackButtonControllerProps = {
  onBack: () => void
}

export default function TelegramBackButtonController({
  onBack,
}: TelegramBackButtonControllerProps) {
  useTelegramBackButton(true, onBack)

  return null
}
