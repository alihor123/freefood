import { Slider, SliderFill, SliderThumb, SliderTrack } from "react-aria-components"
import styles from "./DiscountSlider.module.css"

type DiscountSliderProps = {
  value: number
  onChange: (value: number) => void
  min?: number
  label?: string
}

// Показывает ползунок выбора минимальной скидки.
export default function DiscountSlider({ value, onChange, min = 0, label = "Скидка от" }: DiscountSliderProps) {
  return (
    <div>
      <div className={styles.heading}><span>{label}</span><span className={styles.value}>{value}%</span></div>
      <Slider className={styles.slider} aria-label={label} value={value} minValue={min} maxValue={100} step={1}
        onChange={onChange}>
        <SliderTrack className={styles.track}>
          <SliderFill className={styles.range} />
          <SliderThumb className={styles.thumb} aria-label={label} aria-valuetext={`${value}%`} />
        </SliderTrack>
      </Slider>
      <div className={styles.limits} aria-hidden="true"><span>{min}%</span><span>100%</span></div>
    </div>
  )
}
