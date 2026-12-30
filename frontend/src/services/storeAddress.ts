// В списке уже выбран город. Оставляем только улицу и дом, когда город указан первым.
export function storeAddress(address: string, active: boolean) {
  const short = address.replace(/^г\.?\s+[^,]+,\s+/iu, "")
  return active ? short : short + " · Цены недоступны"
}
