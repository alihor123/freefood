import * as Slider from "@radix-ui/react-slider"
import styles from "./DiscountSlider.module.css"

type DiscountSliderProps = {
  value: number
  onChange: (value: number) => void
  min?: number
  label?: string
}

export default function DiscountSlider({ value, onChange, min = 0, label = "Скидка от" }: DiscountSliderProps) {
  return (
    <div>
      <div className={styles.heading}><span>{label}</span><span className={styles.value}>{value}%</span></div>
      <Slider.Root className={styles.slider} value={[value]} min={min} max={100} step={1}
        onValueChange={([next]) => onChange(next)}>
        <Slider.Track className={styles.track}><Slider.Range className={styles.range} /></Slider.Track>
        <Slider.Thumb className={styles.thumb} aria-label={label} aria-valuetext={`${value}%`} />
      </Slider.Root>
      <div className={styles.limits} aria-hidden="true"><span>{min}%</span><span>100%</span></div>
    </div>
  )
}
