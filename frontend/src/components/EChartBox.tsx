import { useEffect, useRef } from 'react'
import * as echarts from 'echarts'

interface EChartBoxProps {
  option: echarts.EChartsOption
  height?: number | string
  onChartClick?: (params: { name: string; seriesName?: string; dataIndex: number }) => void
}

export function EChartBox({ option, height = 340, onChartClick }: EChartBoxProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)
  const clickHandlerRef = useRef(onChartClick)
  clickHandlerRef.current = onChartClick

  useEffect(() => {
    const el = containerRef.current
    if (!el) return
    const chart = echarts.init(el)
    chartRef.current = chart

    const handleClick = (params: unknown) => {
      const p = params as { name?: string; seriesName?: string; dataIndex?: number }
      if (clickHandlerRef.current && p.name !== undefined) {
        clickHandlerRef.current({
          name: p.name,
          seriesName: p.seriesName,
          dataIndex: p.dataIndex ?? 0,
        })
      }
    }
    chart.on('click', handleClick)

    const ro = new ResizeObserver(() => {
      chart.resize()
    })
    ro.observe(el)

    return () => {
      chart.off('click', handleClick)
      ro.disconnect()
      chart.dispose()
      chartRef.current = null
    }
  }, [])

  useEffect(() => {
    if (chartRef.current) {
      chartRef.current.setOption(option, { notMerge: true })
    }
  }, [option])

  return <div ref={containerRef} style={{ width: '100%', height }} />
}
