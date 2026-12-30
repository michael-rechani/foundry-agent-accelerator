import { percent } from '../experiments'

export function HeatCell({ rate }: { rate: number | null }) {
  return (
    <td
      className={
        rate === null
          ? undefined
          : rate === 1
            ? 'presenter-heat-full'
            : rate === 0
              ? 'presenter-heat-none'
              : 'presenter-heat-partial'
      }
    >
      {rate === null ? 'Unavailable' : percent(rate)}
    </td>
  )
}
