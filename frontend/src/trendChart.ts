/**
 * The monthly trend plot's geometry in pixels — the web twin of the
 * Android app's TrendChartGeometry (issue #95): one shared description of
 * where bars and gridlines sit, so drawing and the tap hit targets can
 * never drift apart.
 *
 * The rule: the plot always fills the card's inner width — the content
 * width is max(fixed geometry, available card width). While the fixed
 * geometry fits, the bars keep the original layout exactly: a [barGap]
 * leading slot, then the bars with [barGap] between them, the last bar
 * flush with the plot's end. Once the canvas is wider, the leftover
 * width splits evenly across count + 1 slots — leading, between the
 * bars, and trailing all equal — so the bars spread evenly across the
 * full plot with their widths unchanged, the gaps grown symmetrically,
 * and the gridlines spanning the whole content width.
 */
export interface TrendChartGeometry {
  /** Number of bars (months). */
  count: number
  /** Bar width, px. */
  barWidth: number
  /** The fixed layout's gap between bars, px. */
  barGap: number
  /** The left pad, px, reserved for the Y axis' € labels. */
  leftPad: number
  /** The content (canvas) width, px, the plot must fill. */
  contentWidth: number
  /** The fixed geometry's content width: the left pad plus one full
   * bar+gap slot per bar. */
  fixedWidth: number
  /** True when the canvas is wider than the fixed geometry, so the slots
   * grow and the bars spread to fill it. */
  stretched: boolean
  /** The slot between two bar starts minus the bar width: [barGap] while
   * the fixed geometry fits; once stretched, the whole leftover
   * (contentWidth − leftPad − count·barWidth) splits evenly across the
   * count + 1 slots, so the leading and trailing insets equal the gaps
   * between the bars. */
  gap: number
  /** One column's pitch: the bar width plus the following slot. */
  barStep: number
  /** The left edge of bar [index]. */
  barLeft(index: number): number
  /** The horizontal center of bar [index]. */
  barCenter(index: number): number
}

export function trendChartGeometry({
  count,
  barWidth,
  barGap,
  leftPad,
  contentWidth,
}: {
  /** Number of bars (months). */
  count: number
  /** Bar width, px. */
  barWidth: number
  /** The fixed layout's gap between bars, px. */
  barGap: number
  /** The left pad, px, reserved for the Y axis' € labels. */
  leftPad: number
  /** The content (canvas) width, px, the plot must fill. */
  contentWidth: number
}): TrendChartGeometry {
  if (count < 1) throw new Error('a trend chart needs at least one bar')
  if (barWidth <= 0) throw new Error('barWidth must be positive')
  if (barGap < 0) throw new Error('barGap must be non-negative')
  if (leftPad < 0) throw new Error('leftPad must be non-negative')
  if (contentWidth < 0) throw new Error('contentWidth must be non-negative')

  const fixedWidth = leftPad + count * (barWidth + barGap)
  const gap =
    contentWidth <= fixedWidth
      ? barGap
      : (contentWidth - leftPad - count * barWidth) / (count + 1)
  const barStep = barWidth + gap
  return {
    count,
    barWidth,
    barGap,
    leftPad,
    contentWidth,
    fixedWidth,
    stretched: contentWidth > fixedWidth,
    gap,
    barStep,
    barLeft: (index) => leftPad + gap + index * barStep,
    barCenter: (index) => leftPad + gap + index * barStep + barWidth / 2,
  }
}

/**
 * The tapped bar's value chip top edge (issue #95): the chip floats
 * [chipGap] above the bar's top — and never above the chart's top edge,
 * so a near-full-height bar's chip stays inside the chart. In content
 * pixels, whose y = 0 is the chart's top edge.
 */
export function chipTopForBar(topOfBar: number, chipHeight: number, chipGap: number): number {
  return Math.max(topOfBar - chipGap - chipHeight, 0)
}

/**
 * The tapped bar's value chip left edge (issue #95): centered on the bar
 * and kept inside the chart's sides — a chip wider than the first bar's
 * inset never starts left of the chart, and over the last fixed-layout
 * bar (flush with the content's end) it never runs past the content's
 * right edge.
 */
export function chipLeftForBar(
  barCenter: number,
  chipWidth: number,
  contentWidth: number,
): number {
  return Math.min(
    Math.max(barCenter - chipWidth / 2, 0),
    Math.max(contentWidth - chipWidth, 0),
  )
}

/**
 * The plot's vertical scale in pixels (issue #135). The Expenses and
 * Incomes views only ever draw upwards from a baseline at the plot's
 * bottom; the Savings view's Monthly Savings are signed, so its bars rise
 * above a zero line and hang below it. One rule serves all three: the
 * scale runs from the smallest value (or 0) to the largest (or 0), and
 * the zero line sits where that puts it — at the bottom while nothing is
 * negative, at the top when nothing is positive, never forced to the
 * middle, so a range of months well under their Budget and one barely
 * over it does not waste half the plot on that one.
 */
export interface TrendChartScale {
  /** The y of the zero line, px. */
  zeroY: number
  /** The rectangle of the bar for [value]: from the zero line up to the
   * value when positive, from the zero line down to it when negative. A
   * zero value has no bar (height 0); any other is at least
   * [minBarHeight] high, growing away from the zero line, so a few cents
   * still show. */
  bar(value: number): { y: number; height: number }
  /** The values the gridlines sit at, lowest first: 0 and every step of a
   * quarter of the scale's larger side that falls inside the scale. */
  ticks: number[]
  /** The y of [value], px. */
  y(value: number): number
}

export function trendChartScale({
  values,
  plotTop,
  plotHeight,
  minBarHeight = 0,
}: {
  /** The bars' values, euros; negative only in the Savings view. */
  values: number[]
  /** The plot's top edge, px. */
  plotTop: number
  /** The plot's height, px. */
  plotHeight: number
  /** The least height of a non-zero bar, px. */
  minBarHeight?: number
}): TrendChartScale {
  let top = Math.max(...values, 0)
  let bottom = Math.min(...values, 0)
  // Never scale to less than one euro on a one-sided range, so an all-zero
  // range still has a plot and cents do not fill the chart.
  if (bottom === 0) top = Math.max(top, 1)
  else if (top === 0) bottom = Math.min(bottom, -1)
  const span = top - bottom
  const y = (value: number) => plotTop + ((top - value) / span) * plotHeight
  const zeroY = y(0)
  const step = Math.max(top, -bottom) / 4
  const ticks: number[] = []
  for (let k = Math.ceil(bottom / step); k <= Math.floor(top / step); k += 1) {
    ticks.push(k === 0 ? 0 : k * step)
  }
  return {
    zeroY,
    y,
    ticks,
    bar: (value) => {
      if (value === 0) return { y: zeroY, height: 0 }
      const height = Math.max(Math.abs(y(value) - zeroY), minBarHeight)
      return { y: value > 0 ? zeroY - height : zeroY, height }
    },
  }
}
