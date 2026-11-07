import type { ReactNode } from "react"
import { Button, Dialog, Heading, Modal, ModalOverlay } from "react-aria-components"
import CloseIcon from "../../assets/icons/close.svg?react"
import styles from "./BottomSheet.module.css"

type BottomSheetProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  children: ReactNode
  size?: "tall"
}

export default function BottomSheet({ open, onOpenChange, title, children, size }: BottomSheetProps) {
  function closeSheet() {
    onOpenChange(false)
  }

  return (
    <ModalOverlay
      isOpen={open}
      onOpenChange={onOpenChange}
      isDismissable
      className={styles.overlay}
    >
      <Modal className={`${styles.sheet} ${size === "tall" ? styles.tall : ""}`}>
        <Dialog aria-label={title} className={styles.dialog}>
          <div className={styles.handle} aria-hidden="true" />
          <div className={styles.header}>
            <Heading slot="title" className={styles.title}>{title}</Heading>
            <Button className={styles.close} aria-label="Закрыть" onPress={closeSheet}>
              <CloseIcon className={styles.icon} aria-hidden="true" />
            </Button>
          </div>
          <div className={styles.body}>{children}</div>
        </Dialog>
      </Modal>
    </ModalOverlay>
  )
}
