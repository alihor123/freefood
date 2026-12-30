import { motion } from "framer-motion"
import { useId, useLayoutEffect, useRef, useState } from "react"
import { useFilter } from "react-aria-components"
import ChevronDownIcon from "../../assets/icons/chevron-down.svg?react"
import CloseIcon from "../../assets/icons/close.svg?react"
import styles from "./SearchCheckboxList.module.css"

export type SearchCheckboxOption = {
  id: number
  label: string
  disabled?: boolean
}

type SearchCheckboxListProps = {
  options: SearchCheckboxOption[]
  selectedIds: number[]
  onSelectionChange: (ids: number[]) => void
  searchLabel: string
  searchPlaceholder: string
  listLabel: string
  emptyMessage: string
  showEmptyMessage?: boolean
}

// Даёт одинаковый локальный поиск, раскрытие и анимацию спискам фильтров.
export default function SearchCheckboxList({
  options,
  selectedIds,
  onSelectionChange,
  searchLabel,
  searchPlaceholder,
  listLabel,
  emptyMessage,
  showEmptyMessage = true
}: SearchCheckboxListProps) {
  // Поиск и раскрытие живут только внутри списка, без изменений URL.
  const [query, setQuery] = useState("")
  const [expanded, setExpanded] = useState(false)
  // Измеряет содержимое для плавного раскрытия на его полную высоту.
  const [contentHeight, setContentHeight] = useState(0)
  const listRef = useRef<HTMLDivElement>(null)
  const viewportRef = useRef<HTMLDivElement>(null)
  const listId = useId()
  const { contains } = useFilter({ sensitivity: "base" })
  const visibleOptions = options.filter(({ label }) => contains(label, query))

  useLayoutEffect(function observeListHeight() {
    const list = listRef.current
    if (!list) return

    function updateHeight() {
      const currentList = listRef.current
      if (currentList) setContentHeight(Math.ceil(currentList.getBoundingClientRect().height))
    }

    updateHeight()
    const observer = new ResizeObserver(updateHeight)
    observer.observe(list)
    return function stopObservingList() {
      observer.disconnect()
    }
  }, [])

  // Ввод раскрывает список и возвращает его к началу.
  function changeQuery(value: string) {
    if (viewportRef.current) viewportRef.current.scrollTop = 0
    setExpanded(true)
    setQuery(value)
  }

  // Стрелка раскрывает или полностью сворачивает список.
  function toggleExpanded() {
    if (viewportRef.current) viewportRef.current.scrollTop = 0
    setExpanded((current) => !current)
  }

  // Возвращает родителю новый массив выбранных значений.
  function toggleOption(id: number) {
    onSelectionChange(selectedIds.includes(id)
      ? selectedIds.filter((selectedId) => selectedId !== id)
      : [...selectedIds, id])
  }

  return (
    <div className={styles.filter}>
      <div className={styles.searchField}>
        <input
          className={styles.search}
          value={query}
          onFocus={() => setExpanded(true)}
          onClick={() => setExpanded(true)}
          onChange={(event) => changeQuery(event.target.value)}
          placeholder={searchPlaceholder}
          aria-label={searchLabel}
        />
        {query && (
          <button
            type="button"
            className={styles.clear}
            onClick={() => changeQuery("")}
            aria-label="Очистить поиск"
          >
            <CloseIcon aria-hidden="true" />
          </button>
        )}
        <button
          type="button"
          className={styles.expandButton}
          onClick={toggleExpanded}
          aria-expanded={expanded}
          aria-controls={listId}
          aria-label={expanded ? "Свернуть список" : "Показать весь список"}
        >
          <ChevronDownIcon className={styles.expandIcon} aria-hidden="true" />
        </button>
      </div>
      <motion.div
        ref={viewportRef}
        className={styles.viewport}
        inert={!expanded}
        aria-hidden={!expanded}
        initial={false}
        animate={{ height: expanded ? contentHeight : 0, marginTop: expanded ? 10 : 0 }}
        transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
      >
        <div id={listId} ref={listRef} className={styles.options} role="group" aria-label={listLabel}>
          {visibleOptions.map((option) => (
            <label className={styles.checkbox} key={option.id}>
              <input
                type="checkbox"
                disabled={option.disabled}
                checked={selectedIds.includes(option.id)}
                onChange={() => toggleOption(option.id)}
              />
              {option.label}
            </label>
          ))}
          {visibleOptions.length === 0 && showEmptyMessage && (
            <div className={styles.empty}>{emptyMessage}</div>
          )}
        </div>
      </motion.div>
    </div>
  )
}
