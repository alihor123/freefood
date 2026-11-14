import SearchCheckboxList from "../../components/SearchCheckboxList/SearchCheckboxList"
import type { Category } from "./catalog.api"

type CategoryFilterProps = {
  categories: Category[]
  selectedIds: number[]
  onSelectionChange: (ids: number[]) => void
}

// Отображает поиск и выбор категорий.
export default function CategoryFilter({
  categories,
  selectedIds,
  onSelectionChange
}: CategoryFilterProps) {
  return (
    <SearchCheckboxList
      options={categories.map(({ id, name }) => ({ id, label: name }))}
      selectedIds={selectedIds}
      onSelectionChange={onSelectionChange}
      searchLabel="Поиск по категориям"
      searchPlaceholder="Поиск по категориям"
      listLabel="Категории"
      emptyMessage="Категории не найдены"
    />
  )
}
