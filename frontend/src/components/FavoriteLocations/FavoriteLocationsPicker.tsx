import { useEffect, useRef, useState } from "react"
import { Button, Dialog, DialogTrigger, Input, ListBox, ListBoxItem, Popover, SearchField } from "react-aria-components"
import { Api } from "../../services/api"
import { getTelegramInitData } from "../../services/helpers"
import { getPlatform, getVkLaunchParams } from "../../services/platform"
import { parseApiResponse } from "../../services/response"
import { useToast } from "../../contexts/ToastContext"
import { useRouteSheet } from "../../hooks/useRouteSheet"
import TelegramBackButtonController from "../TelegramBackButton/TelegramBackButtonController"
import BottomLoader from "../Loading/BottomLoader"
import { z } from "zod"
import { storeAddress } from "../../services/storeAddress"
import StoreLogo from "../StoreLogo/StoreLogo"
import SearchIcon from "../../assets/icons/search.svg?react"
import CloseIcon from "../../assets/icons/close.svg?react"
import ChevronDownIcon from "../../assets/icons/chevron-down.svg?react"
import SelectedStar from "../../assets/icons/star-selected.svg?react"
import UnselectedStar from "../../assets/icons/star-unselected.svg?react"
import styles from "./FavoriteLocationsPicker.module.css"

const storeSchema = z.object({ id: z.number(), name: z.string(), logo_url: z.string().nullable().optional(), selected_location_ids: z.array(z.number()), total_locations: z.number(), active_locations: z.number().optional(), selection_limit: z.number() })
const storesSchema = z.object({ items: z.array(storeSchema), limit: z.number() })
const locationSchema = z.object({ id: z.number(), address: z.string(), is_active: z.boolean().default(true), is_selected: z.boolean() })
const locationsSchema = z.object({
  items: z.array(locationSchema), total: z.number(), page: z.number(), page_size: z.number(),
  pages: z.number(), limit: z.number(), selection_limit: z.number(), selected_count: z.number()
})
type Store = z.infer<typeof storeSchema>
type Location = z.infer<typeof locationSchema>
type LocationsPage = z.infer<typeof locationsSchema>
type FavoriteLocationsPickerProps = {
  cityId: number
  registration?: boolean
  value?: Record<number, number[]>
  onChange?: (value: Record<number, number[]>) => void
  onReady?: (ready: boolean) => void
  onPersistedChange?: () => void
}

// Показывает магазины города и позволяет отметить избранные адреса.
export default function FavoriteLocationsPicker({ cityId, registration = false, value, onChange, onReady, onPersistedChange }: FavoriteLocationsPickerProps) {
  const { showToast } = useToast()
  const addressSheet = useRouteSheet("addresses")
  // Хранит магазины и город, для которого они получены.
  const [stores, setStores] = useState<Store[]>([])
  // Хранит выбор независимо от текущей страницы и поиска.
  const [savedSelection, setSelectedByStore] = useState<Record<number, number[]>>({})
  const selectedByStore = value ?? savedSelection
  // Хранит состояние загрузки списка магазинов.
  const [isLoadingStores, setIsLoadingStores] = useState(true)
  // Хранит город, которому соответствуют загруженные магазины.
  const [loadedCityId, setLoadedCityId] = useState<number | null>(null)
  // Хранит ошибку загрузки магазинов.
  const [storeError, setStoreError] = useState(false)
  // Хранит открытый магазин и текущий поиск адресов.
  const [activeStore, setActiveStore] = useState<Store | null>(null)
  const [search, setSearch] = useState("")
  // Хранит загруженные адреса и метаданные страниц.
  const [locations, setLocations] = useState<Location[]>([])
  const [pageInfo, setPageInfo] = useState<LocationsPage | null>(null)
  // Хранит состояние загрузки списка и следующих страниц.
  const [loadingLocations, setLoadingLocations] = useState(false)
  // Во время поиска сохраняем высоту списка до прихода новых адресов.
  const [loadingHeight, setLoadingHeight] = useState(0)
  const [loadingMore, setLoadingMore] = useState(false)
  // Хранит адреса с ожидающим сохранением.
  const [pendingIds, setPendingIds] = useState<number[]>([])
  // Хранит ошибку загрузки адресов.
  const [error, setError] = useState(false)
  // Ссылается на область прокрутки и маркер конца списка.
  const listRef = useRef<HTMLDivElement>(null)
  const endRef = useRef<HTMLDivElement>(null)
  // Запоминает фокус поиска перед выбором адреса.
  const searchInputRef = useRef<HTMLInputElement>(null)
  const searchWasFocusedRef = useRef(false)
  // Защищает список от ответов предыдущего запроса.
  const requestId = useRef(0)
  // Хранит последнее состояние выбора для обработчиков запросов.
  const selectedRef = useRef(selectedByStore)
  // Используется для защиты страниц от смены города, магазина и поиска.
  const queryKeyRef = useRef("")
  selectedRef.current = selectedByStore
  queryKeyRef.current = `${cityId}:${activeStore?.id ?? ""}:${search.trim()}`

  async function fetchLocationsPage(storeId: number, page: number, searchValue: string) {
    const search = searchValue.trim()
    if (registration) {
      const response = await Api.fetchPost("/api/registration/locations", {
        platform: getPlatform() === "vk" ? "vk" : "telegram",
        init_data: getPlatform() === "vk" ? getVkLaunchParams() : getTelegramInitData(),
        city_id: cityId,
        store_id: storeId,
        selected_location_ids: selectedRef.current[storeId] ?? [],
        search: search || null,
        page,
        page_size: 30
      }, {}, false, false)
      return parseApiResponse(response, locationsSchema)
    }

    const params = new URLSearchParams({ store_id: String(storeId), page: String(page), page_size: "30" })
    if (search) params.set("search", search)
    const response = await Api.fetchGet(`/api/favorite-locations?${params}`)
    return parseApiResponse(response, locationsSchema)
  }

  useEffect(function clearClosedAddressSheet() {
    if (!addressSheet.open) setActiveStore(null)
  }, [addressSheet.open])



  useEffect(function loadStores() {
    let cancelled = false
    setIsLoadingStores(true)
    setStoreError(false)
    onReady?.(false)
    setLoadedCityId(null)
    setStores([])
    setActiveStore(null)
    setSelectedByStore(value ?? {})
    selectedRef.current = value ?? {}
    const request = registration
      ? Api.fetchPost("/api/registration/stores", {
          platform: getPlatform() === "vk" ? "vk" : "telegram",
          init_data: getPlatform() === "vk" ? getVkLaunchParams() : getTelegramInitData(), city_id: cityId
        }, {}, false, false)
      : Api.fetchGet(`/api/favorite-locations/stores?city_id=${cityId}`)
    async function requestStores() {
      try {
        const response = await request
        const data = await parseApiResponse(response, storesSchema)
        if (cancelled) return
        setStores(data.items)
        setLoadedCityId(cityId)
        if (!value || Object.keys(value).length === 0) {
          const initial = Object.fromEntries(data.items.map((store) => [store.id, registration ? [] : store.selected_location_ids]))
          setSelectedByStore(initial)
          selectedRef.current = initial
          if (registration) onChange?.(initial)
        }
        onReady?.(true)
      } catch {
        if (cancelled) return
        setStoreError(true)
        onReady?.(false)
      } finally {
        if (!cancelled) setIsLoadingStores(false)
      }
    }
    void requestStores()
    return function cancelStoreRequest() { cancelled = true }
  }, [cityId, registration])

  // Держит изменение чернового выбора в одном месте для обеих точек входа.
  // Обновляет общий выбор и сообщает его родительской форме.
  function updateSelection(storeId: number, locationId: number, selected: boolean) {
    const current = selectedRef.current
    const nextIds = selected
      ? [...(current[storeId] ?? []), locationId]
      : (current[storeId] ?? []).filter((id) => id !== locationId)
    const next = { ...current, [storeId]: nextIds }
    selectedRef.current = next
    setSelectedByStore(next)
    onChange?.(next)
    return nextIds
  }

  // Загружает первую страницу после открытия и при смене поиска.
  useEffect(function loadLocationPage() {
    const id = ++requestId.current
    if (!activeStore) {
      setLocations([])
      setPageInfo(null)
      setLoadingLocations(false)
      setLoadingMore(false)
      return
    }
    const storeId = activeStore.id
    setLocations([])
    setPageInfo(null)
    setLoadingLocations(true)
    setError(false)
    const queryKey = queryKeyRef.current
    const timer = window.setTimeout(() => {
      async function requestLocations() {
        try {
          const data = await fetchLocationsPage(storeId, 1, search)
          if (requestId.current !== id || queryKeyRef.current !== queryKey) return
          setLocations(data.items)
          setPageInfo(data)
        } catch {
          if (requestId.current === id && queryKeyRef.current === queryKey) setError(true)
        } finally {
          if (requestId.current === id && queryKeyRef.current === queryKey) setLoadingLocations(false)
        }
      }
      void requestLocations()
    }, search ? 200 : 0)
    return () => window.clearTimeout(timer)
  }, [activeStore, cityId, registration, search])

  // Догружает страницы при прокрутке к концу списка.
  useEffect(function observeLocationListEnd() {
    const root = listRef.current
    const target = endRef.current
    if (!activeStore || !root || !target || !pageInfo || pageInfo.page >= pageInfo.pages || loadingLocations) return
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) void loadNextPage()
    }, { root, rootMargin: "0px 0px 180px 0px" })
    observer.observe(target)
    return () => observer.disconnect()
  }, [activeStore, pageInfo, loadingLocations, loadingMore, search])

  // Загружает следующую страницу только для текущего запроса.
  async function loadNextPage() {
    if (!activeStore || !pageInfo || loadingMore || pageInfo.page >= pageInfo.pages) return
    const currentRequestId = requestId.current
    const currentQueryKey = queryKeyRef.current
    setLoadingMore(true)
    const nextPage = pageInfo.page + 1
    try {
      const data = await fetchLocationsPage(activeStore.id, nextPage, search)
      if (requestId.current !== currentRequestId || queryKeyRef.current !== currentQueryKey) return
      setLocations((current) => [...current, ...data.items])
      setPageInfo(data)
    } catch {
      if (requestId.current === currentRequestId && queryKeyRef.current === currentQueryKey) setError(true)
    } finally {
      setLoadingMore(false)
    }
  }

  // Переключает адрес с оптимистичным сохранением для профиля.
  async function toggleLocation(location: Location) {
    if (!activeStore || pendingIds.includes(location.id)) return
    const currentIds = selectedRef.current[activeStore.id] ?? []
    const selected = !currentIds.includes(location.id)
    if (selected && currentIds.length >= activeStore.selection_limit) return
    updateSelection(activeStore.id, location.id, selected)
    setLocations((current) => current.map((item) => item.id === location.id ? { ...item, is_selected: selected } : item))
    if (registration) return
    setPendingIds((ids) => [...ids, location.id])
    try {
      const response = await Api.fetchPut(`/api/favorite-locations/${location.id}`, { selected })
      await parseApiResponse(response, z.object({ selected: z.boolean() }))
      onPersistedChange?.()
    } catch (requestError: unknown) {
      const current = selectedRef.current[activeStore.id] ?? []
      const rollbackIds = selected
        ? current.filter((id) => id !== location.id)
        : [...current, location.id]
      const rollback = { ...selectedRef.current, [activeStore.id]: rollbackIds }
      selectedRef.current = rollback
      setSelectedByStore(rollback)
      onChange?.(rollback)
      setLocations((current) => current.map((item) => item.id === location.id ? { ...item, is_selected: !selected } : item))
      const message = requestError instanceof Error ? requestError.message : "Не удалось сохранить адрес"
      showToast({ message, type: "error" })
    } finally {
      setPendingIds((ids) => ids.filter((id) => id !== location.id))
    }
  }

  return (
    <div className={styles.picker}>
      {addressSheet.open && activeStore && (
        <TelegramBackButtonController onBack={addressSheet.close} />
      )}
      {isLoadingStores && <div className={styles.message}>Загружаем магазины…</div>}
      {storeError && <div className={styles.message}>Не удалось загрузить магазины</div>}
      {!isLoadingStores && !storeError && loadedCityId === cityId && stores.map((store) => {
        const count = selectedByStore[store.id]?.length ?? 0
        return (
          <DialogTrigger key={store.id} isOpen={addressSheet.open && activeStore?.id === store.id} onOpenChange={(open) => {
            if (open) {
              setActiveStore(store)
              setLoadingLocations(true)
              setLoadingHeight(store.total_locations * 44 + 1)
              setSearch("")
              addressSheet.setOpen(true)
            } else addressSheet.setOpen(false)
          }}>
            <Button className={styles.storeButton}>
              <StoreLogo name={store.name} logoUrl={store.logo_url} className={styles.logo} />
              <span className={styles.storeName}>
                {store.name}
                {store.active_locations !== undefined && store.active_locations < store.total_locations && (
                  <span className={styles.coverage}>Всего {store.total_locations} · доступно {store.active_locations}</span>
                )}
              </span>
              <span className={styles.storeCount}>{count} из {store.selection_limit}</span>
              <ChevronDownIcon className={styles.chevron} aria-hidden="true" />
            </Button>
            <Popover className={styles.popover} placement="bottom" containerPadding={16} shouldFlip scrollRef={listRef} shouldCloseOnInteractOutside={() => true}>
              <Dialog aria-label={`Магазины ${store.name}`} className={styles.dialog}>
                <div className={styles.header}>
                  <SearchField aria-label="Поиск адреса" className={styles.search} value={search} onChange={(value) => {
                    setLoadingHeight(listRef.current?.clientHeight ?? 0)
                    setSearch(value)
                  }}>
                    <SearchIcon aria-hidden="true" />
                    <Input ref={searchInputRef} placeholder="Поиск адреса" />
                    <Button className={styles.clearSearch} aria-label="Очистить поиск"><CloseIcon aria-hidden="true" /></Button>
                  </SearchField>
                </div>
                <div
                  className={styles.locationList}
                  ref={listRef}
                  style={{ height: loadingLocations ? loadingHeight : undefined }}
                >
                  <ListBox aria-label="Адреса магазинов" selectionMode="none" className={styles.locationOptions}>
                  {locations.map((location) => {
                    const selected = (selectedByStore[store.id] ?? []).includes(location.id)
                    const atLimit = !selected && (selectedByStore[store.id]?.length ?? 0) >= store.selection_limit
                    const disabled = !location.is_active || atLimit
                    return <ListBoxItem key={location.id} id={location.id} textValue={location.address} isDisabled={disabled || pendingIds.includes(location.id)} className={`${styles.location} ${selected ? styles.selected : ""} ${disabled ? styles.limitReached : ""}`} onPointerDown={() => { searchWasFocusedRef.current = document.activeElement === searchInputRef.current }}
                      onAction={() => {
                        void toggleLocation(location)
                        if (searchWasFocusedRef.current) searchInputRef.current?.focus({ preventScroll: true })
                        searchWasFocusedRef.current = false
                      }}>
                      <span>{storeAddress(location.address, location.is_active)}</span>{selected ? <SelectedStar className={styles.star} aria-label="Выбрано" /> : <UnselectedStar className={styles.star} aria-label="Не выбрано" />}
                    </ListBoxItem>
                  })}
                  </ListBox>
                  <div ref={endRef} className={styles.endMarker} />
                  {loadingLocations && <div className={styles.loading} role="status">Загружаем адреса…</div>}
                  {loadingMore && <BottomLoader />}
                  {error && <div className={styles.message}>Не удалось загрузить адреса</div>}
                  {!loadingLocations && !error && locations.length === 0 && <div className={styles.message}>Адреса не найдены</div>}
                </div>
              </Dialog>
            </Popover>
          </DialogTrigger>
        )
      })}
    </div>
  )
}
