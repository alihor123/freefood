import type { ComponentType, SVGProps } from "react"

import AlcoholIcon from "../assets/categories/custom/alcohol.svg?react"
import ReadyMealsIcon from "../assets/categories/custom/ready_meals.svg?react"
import DairyIcon from "../assets/categories/custom/dairy.svg?react"
import BabyFoodIcon from "../assets/categories/custom/baby_food.svg?react"
import ProduceIcon from "../assets/categories/custom/produce.svg?react"
import BakeryIcon from "../assets/categories/custom/bakery.svg?react"
import PantryIcon from "../assets/categories/custom/pantry.svg?react"
import CondimentsIcon from "../assets/categories/custom/condiments.svg?react"
import FishIcon from "../assets/categories/custom/fish.svg?react"
import MeatIcon from "../assets/categories/custom/meat.svg?react"
import SausageIcon from "../assets/categories/custom/sausage.svg?react"
import FrozenIcon from "../assets/categories/custom/frozen.svg?react"
import SweetsIcon from "../assets/categories/custom/sweets.svg?react"
import SnacksIcon from "../assets/categories/custom/snacks.svg?react"
import HotDrinksIcon from "../assets/categories/custom/hot_drinks.svg?react"
import DrinksIcon from "../assets/categories/custom/drinks.svg?react"
import EnergyDrinksIcon from "../assets/categories/custom/energy_drinks.svg?react"
import ToysIcon from "../assets/categories/custom/toys.svg?react"
import BabyCareIcon from "../assets/categories/custom/baby_care.svg?react"
import PersonalCareIcon from "../assets/categories/custom/personal_care.svg?react"
import CleaningIcon from "../assets/categories/custom/cleaning.svg?react"
import PetSuppliesIcon from "../assets/categories/custom/pet_supplies.svg?react"
import PaperGoodsIcon from "../assets/categories/custom/paper_goods.svg?react"
import HomeIcon from "../assets/categories/custom/home.svg?react"
import ElectronicsIcon from "../assets/categories/custom/electronics.svg?react"
import HealthIcon from "../assets/categories/custom/health.svg?react"
import OtherIcon from "../assets/categories/custom/other.svg?react"
import CannedIcon from "../assets/categories/custom/canned.svg?react"
import AutoIcon from "../assets/categories/custom/auto.svg?react"
import GardenIcon from "../assets/categories/custom/garden.svg?react"
import SportIcon from "../assets/categories/custom/sport.svg?react"
import StationeryIcon from "../assets/categories/custom/stationery.svg?react"

// Универсальные названия категорий из backend/app/catalog/category_mapping.py.
export const categoryIcons: Partial<Record<string, ComponentType<SVGProps<SVGSVGElement>>>> = {
  "Алкоголь": AlcoholIcon,
  "Готовая еда": ReadyMealsIcon,
  "Молочные продукты и яйца": DairyIcon,
  "Детское питание": BabyFoodIcon,
  "Овощи, фрукты и зелень": ProduceIcon,
  "Хлеб и выпечка": BakeryIcon,
  "Бакалея": PantryIcon,
  "Соусы, масла и приправы": CondimentsIcon,
  "Рыба и морепродукты": FishIcon,
  "Мясо и птица": MeatIcon,
  "Колбасы и сосиски": SausageIcon,
  "Замороженные продукты": FrozenIcon,
  "Сладости и десерты": SweetsIcon,
  "Снеки, орехи и сухофрукты": SnacksIcon,
  "Кофе, чай и какао": HotDrinksIcon,
  "Вода и прохладительные напитки": DrinksIcon,
  "Энергетики": EnergyDrinksIcon,
  "Игрушки": ToysIcon,
  "Подгузники и детский уход": BabyCareIcon,
  "Уход и гигиена": PersonalCareIcon,
  "Стирка и уборка": CleaningIcon,
  "Товары для животных": PetSuppliesIcon,
  "Бумага и салфетки": PaperGoodsIcon,
  "Товары для дома": HomeIcon,
  "Техника и электроника": ElectronicsIcon,
  "Аптечка": HealthIcon,
  "Другое": OtherIcon,
  "Консервация": CannedIcon,
  "Автотовары": AutoIcon,
  "Дача и сад": GardenIcon,
  "Спорт и отдых": SportIcon,
  "Канцтовары и творчество": StationeryIcon,
}
