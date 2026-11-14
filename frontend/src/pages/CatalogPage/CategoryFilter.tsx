import { motion } from "framer-motion"
import { useId, useLayoutEffect, useRef, useState } from "react"
import { useFilter } from "react-aria-components"
import ChevronDownIcon from "../../assets/icons/chevron-down.svg?react"
import CloseIcon from "../../assets/icons/close.svg?react"
import type { Category } from "./catalog.api"
import styles from "./CatalogPage.module.css"

type CategoryFilterProps = {
  categories: Category[]
  selectedIds: number[]
  onSelectionChange: (ids: number[]) => void
}

// Скрывает список целиком или плавно раскрывает все категории.
export default function CategoryFilter({ categories, selectedIds, onSelectionChange }: CategoryFilterProps) {
  // Поиск и раскрытие относятся только к открытому окну фильтров.
  const [query, setQuery] = useState("")
  const [expanded, setExpanded] = useState(false)
  const [contentHeight, setContentHeight] = useState(0)
  // Измеряем сам список, чтобы анимация учитывала переносы строк и результаты поиска.
  const listRef = useRef<HTMLDivElement>(null)
  const viewportRef = useRef<HTMLDivElement>(null)
  const listId = useId()
  const { contains } = useFilter({ sensitivity: "base" })
  const visibleCategories = categories.filter(({ name }) => contains(name, query))

  useLayoutEffect(function observeListHeight() {
    const list = listRef.current
    if (!list) return

    // Числовая высота позволяет плавно сдвигать остальные поля, без масштабирования текста.
    function updateHeight() {
      const currentList = listRef.current
      if (currentList) setContentHeight(Math.ceil(currentList.getBoundingClientRect().height))
    }

    updateHeight()
    const observer = new ResizeObserver(updateHeight)
    observer.observe(list)
    return () => observer.disconnect()
  }, [])

  // Показывает начало новых результатов, даже если старый список был прокручен.
  function changeQuery(value: string) {
    if (viewportRef.current) viewportRef.current.scrollTop = 0
    setExpanded(true)
    setQuery(value)
  }

  // Поиск только раскрывает список, даже если пользователь не меняет текст.
  function openList() {
    setExpanded(true)
  }

  // При раскрытии возвращает начало списка в видимую область.
  function toggleExpanded() {
    if (viewportRef.current) viewportRef.current.scrollTop = 0
    setExpanded((current) => !current)
  }

  // Добавляет или снимает категорию, сохраняя остальные выбранные значения.
  function toggleCategory(id: number) {
    onSelectionChange(selectedIds.includes(id)
      ? selectedIds.filter((selectedId) => selectedId !== id)
      : [...selectedIds, id])
  }

  return (
    <div className={styles.categoryFilter}>
      <div className={styles.categorySearchField}>
        <input className={styles.categorySearch} value={query} onFocus={openList} onClick={openList} onChange={(event) => changeQuery(event.target.value)} placeholder="Поиск по категориям" aria-label="Поиск по категориям" />
        {query && <button type="button" className={styles.categorySearchClear} onClick={() => changeQuery("")} aria-label="Очистить поиск по категориям"><CloseIcon aria-hidden="true" /></button>}
        <button type="button" className={styles.categoryExpandButton} onClick={toggleExpanded} aria-expanded={expanded} aria-controls={listId} aria-label={expanded ? "Свернуть список категорий" : "Показать все категории"}>
          <ChevronDownIcon className={styles.categoryExpandIcon} aria-hidden="true" />
        </button>
      </div>
      <motion.div ref={viewportRef} className={styles.categoryViewport} inert={!expanded} aria-hidden={!expanded}
        initial={false} animate={{ height: expanded ? contentHeight : 0, marginTop: expanded ? 10 : 0 }} transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}>
        <div id={listId} ref={listRef} className={styles.categoryOptions} role="group" aria-label="Категории">
          {visibleCategories.map((category) => (
            <label className={styles.checkbox} key={category.id}>
              <input type="checkbox" checked={selectedIds.includes(category.id)} onChange={() => toggleCategory(category.id)} />
              {category.name}
            </label>
          ))}
          {visibleCategories.length === 0 && <div className={styles.categoryEmpty}>Категории не найдены</div>}
        </div>
      </motion.div>
    </div>
  )
}
