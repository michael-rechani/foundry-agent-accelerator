// The chart parts of the Evaluate page. Plain SVG and React, with their styles in charts.css.
// Every chart draws only values it is given and has a text alternative.
export { BarList, type BarListItem, type BarListProps } from './BarList'
export { ChartCard, type ChartCardProps } from './ChartCard'
export { DeltaPill, type DeltaPillProps } from './DeltaPill'
export {
  KpiIcon,
  KpiRow,
  KpiTile,
  type KpiIconName,
  type KpiTileProps,
} from './KpiTile'
export { ChartLowData, LineChart, type LineChartProps } from './LineChart'
export { LimitLine } from './LimitLine'
export { SeriesSparkline, type SeriesSparklineProps } from './SeriesSparkline'
export { Sparkbars, type SparkbarsProps } from './Sparkbars'
export { Sparkline, type SparklineProps } from './Sparkline'
export { StackedBar, type StackedBarProps } from './StackedBar'
export { TimeSeriesChart, type TimeSeriesChartProps } from './TimeSeriesChart'
export {
  MIN_SERIES_POINTS,
  axisLabel,
  measuredCount,
  type TimeMoment,
  type TimeSeries,
} from './timeseries'
export {
  MIN_TREND_POINTS,
  deltaTone,
  isTrend,
  statusAgainst,
  statusWords,
  type ChartTone,
  type DeltaTone,
  type LinePoint,
  type PointStatus,
  type Segment,
  type Threshold,
} from './geometry'
