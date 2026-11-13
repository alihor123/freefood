import type { ComponentType, SVGProps } from "react"

import drinkIcon from "../assets/categories/drink.svg?react"
import dairyIcon from "../assets/categories/dairy.svg?react"
import produceIcon from "../assets/categories/produce.svg?react"
import meatIcon from "../assets/categories/meat.svg?react"
import fishIcon from "../assets/categories/fish.svg?react"
import bakeryIcon from "../assets/categories/bakery.svg?react"
import pantryIcon from "../assets/categories/pantry.svg?react"
import snackIcon from "../assets/categories/snack.svg?react"
import frozenIcon from "../assets/categories/frozen.svg?react"
import petIcon from "../assets/categories/pet.svg?react"
import careIcon from "../assets/categories/care.svg?react"
import homeIcon from "../assets/categories/home.svg?react"
import organizerIcon from "../assets/categories/organizer.svg?react"
import babyIcon from "../assets/categories/baby.svg?react"

export const categoryIcons: Partial<Record<string, ComponentType<SVGProps<SVGSVGElement>>>> = {
  "Вода": drinkIcon,
  "Вода и напитки": drinkIcon,
  "Газировка": drinkIcon,
  "Кофе": drinkIcon,
  "Какао и цикорий": drinkIcon,
  "Соки и морсы": drinkIcon,
  "Холодный чай и квас": drinkIcon,
  "Вино": drinkIcon,
  "Крепкий алкоголь": drinkIcon,
  "Пиво, коктейли": drinkIcon,
  "Энергетики и пиво": drinkIcon,
  "Чай": drinkIcon,
  "Молоко, масло, яйца": dairyIcon,
  "Йогурты и десерты": dairyIcon,
  "Кефир, сметана, творог": dairyIcon,
  "Сыры": dairyIcon,
  "Овощи и грибы": produceIcon,
  "Овощи и ягоды": produceIcon,
  "Овощи, грибы, зелень": produceIcon,
  "Фрукты и ягоды": produceIcon,
  "Мясо": meatIcon,
  "Мясо и птица": meatIcon,
  "Птица": meatIcon,
  "Колбасы и сосиски": meatIcon,
  "Рыба": fishIcon,
  "Крабовые палочки": fishIcon,
  "Хлеб": bakeryIcon,
  "Выпечка": bakeryIcon,
  "Всё для выпечки": bakeryIcon,
  "Торты и десерты": bakeryIcon,
  "Торты и пирожные": bakeryIcon,
  "Завтраки": pantryIcon,
  "Варенье, мёд, пасты": pantryIcon,
  "Растительные масла": pantryIcon,
  "Соусы": pantryIcon,
  "Сухофрукты и орехи": pantryIcon,
  "Макароны": pantryIcon,
  "Крупы и сухие завтраки": pantryIcon,
  "Сахар, соль и специи": pantryIcon,
  "Шоколад и конфеты": snackIcon,
  "Печенье, вафли, пряники": snackIcon,
  "Чипсы, сухарики": snackIcon,
  "Икра, пасты, закуски": snackIcon,
  "Мармелад, леденцы, жвачка": snackIcon,
  "Снеки и семечки": snackIcon,
  "Сладости с пользой": snackIcon,
  "Мороженое": frozenIcon,
  "Пельмени и вареники": frozenIcon,
  "Для кошек": petIcon,
  "Для собак": petIcon,
  "Аксессуары для животных": petIcon,
  "Личная гигиена": careIcon,
  "Гигиена и уход": careIcon,
  "Аптечка": careIcon,
  "Для лица и тела": careIcon,
  "Уход для волос": careIcon,
  "Для уборки и стирки": homeIcon,
  "Полезные мелочи": organizerIcon,
  "Стирка и уборка": homeIcon,
  "Бумага и салфетки": homeIcon,
  "Посуда и текстиль": homeIcon,
  "Молочное питание": babyIcon,
  "Детские молочные продукты": babyIcon,
  "Подгузники и салфетки": babyIcon
}

