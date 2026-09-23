<script lang="ts">
  import { onMount } from 'svelte';
  import type { ChartSeries } from '../../types';
  import type Highcharts from 'highcharts';
  import { context } from '../../services/context';
  export let series: ChartSeries[] = [];
  export let type = 'line';
  export let height = 300;
  export let unit = '';
  export let summary = '';
  export let categories: string[] | undefined = undefined;
  export let stock = false;
  export let dark = false;
  export let datetime = true;
  export let retrospective = false;
  export let xTitle = '';
  export let yTitle = '';
  export let marker: number | undefined = undefined;
  export let xCategories: string[] | undefined = undefined;
  export let yCategories: string[] | undefined = undefined;
  let container: HTMLDivElement;
  let chart: Highcharts.Chart | undefined;
  let ready = false;
  let failure = '';
  let generation = 0;
  $: cutoff = $context.active && datetime && !categories && (!retrospective || $context.mode === 'then');
  $: displayed = series.map((s) => ({
    ...s,
    data: cutoff ? s.data.filter((p) => !Array.isArray(p) || p[0] <= Date.parse($context.date)) : s.data,
  }));
  $: hasData = displayed.some((s) => s.data.length > 0);
  async function render(data: ChartSeries[], position: number | undefined) {
    const current = ++generation;
    if (!data.some((s) => s.data.length)) {
      chart?.destroy();
      chart = undefined;
      return;
    }
    try {
      const H = (await import('highcharts')).default;
      if (stock) await import('highcharts/modules/stock');
      if (type === 'heatmap') await import('highcharts/modules/heatmap');
      await import('highcharts/modules/accessibility');
      if (current !== generation || !container) return;
      const ink = dark ? '#e5e8e5' : '#454b50';
      const grid = dark ? '#ffffff16' : '#27363a15';
      const opts = {
        chart: {
          backgroundColor: 'transparent',
          height,
          spacing: [16, 8, 10, 4],
          style: { fontFamily: 'IBM Plex Sans, sans-serif' },
          animation: false,
        },
        title: { text: undefined },
        credits: { enabled: false },
        accessibility: { description: summary, enabled: true },
        colors: ['#8b3147', '#426b7b', '#b08b47', '#69754e', '#85718b'],
        legend: {
          enabled: data.length > 1,
          itemStyle: { color: ink, fontSize: '12px', fontWeight: '400' },
          itemHiddenStyle: { color: '#8c8b89' },
        },
        xAxis: {
          type: datetime && !categories ? 'datetime' : 'linear',
          categories: xCategories || categories,
          title: { text: xTitle, style: { color: ink } },
          lineColor: grid,
          tickColor: grid,
          labels: { style: { color: ink, fontSize: '12px' } },
          crosshair: true,
          ...(position !== undefined
            ? { plotLines: [{ value: position, color: '#b48a50', width: 2, zIndex: 9 }] }
            : {}),
        },
        yAxis: {
          categories: yCategories,
          title: { text: yTitle || unit, style: { color: ink, fontSize: '12px' } },
          gridLineColor: grid,
          labels: { style: { color: ink, fontSize: '12px' } },
          opposite: false,
          plotLines: unit === '%' ? [{ value: 0, color: grid, width: 1 }] : [],
        },
        colorAxis:
          type === 'heatmap'
            ? {
                min: 0,
                ...(unit === 'percentile' ? { max: 100 } : {}),
                stops: [
                  [0, '#b77569'],
                  [0.5, dark ? '#32434a' : '#eee9de'],
                  [1, '#557f70'],
                ],
              }
            : undefined,
        tooltip: {
          shared: type !== 'scatter' && type !== 'heatmap',
          backgroundColor: dark ? '#25333c' : '#fffcf5',
          borderColor: dark ? '#6c7779' : '#d5cfc4',
          style: { color: ink },
          valueDecimals: 2,
          valueSuffix: ' ' + unit,
          ...(datetime ? { xDateFormat: '%b %Y' } : {}),
        },
        plotOptions: {
          series: {
            animation: false,
            marker: { enabled: type === 'scatter' || data.every((s) => s.data.length < 3), radius: 4 },
            lineWidth: 2.2,
            states: { inactive: { opacity: 0.25 } },
          },
          area: { fillOpacity: 0.08 },
          column: { borderWidth: 0 },
          heatmap: {
            borderWidth: 2,
            borderColor: dark ? '#17252d' : '#f4f1e9',
            dataLabels: { enabled: true, color: ink, format: '{point.value:.0f}' },
          },
        },
        rangeSelector: {
          enabled: stock,
          selected: 5,
          inputEnabled: false,
          buttonTheme: {
            fill: 'transparent',
            stroke: grid,
            'stroke-width': 1,
            style: { color: ink },
            states: { select: { fill: dark ? '#526970' : '#ddd7ca', style: { color: ink } } },
          },
        },
        navigator: {
          enabled: stock,
          height: 35,
          maskFill: '#8b314720',
          outlineColor: grid,
          series: { color: '#8b3147', fillOpacity: 0.07 },
        },
        scrollbar: { enabled: false },
        series: data.map((s) => ({ ...s, type: s.type || type })),
        responsive: {
          rules: [
            {
              condition: { maxWidth: 480 },
              chartOptions: {
                legend: { itemDistance: 12 },
                xAxis: { tickPixelInterval: 90 },
                plotOptions: { series: { lineWidth: 2 } },
              },
            },
          ],
        },
      } as Highcharts.Options;
      chart?.destroy();
      chart = stock ? H.stockChart(container, opts) : H.chart(container, opts);
      failure = '';
    } catch {
      failure = 'This chart could not be drawn. The accessible data summary remains available below.';
    }
  }
  onMount(() => {
    ready = true;
    return () => {
      generation++;
      chart?.destroy();
    };
  });
  $: if (ready) {
    void [type, height, unit, categories, stock, dark, xTitle, yTitle, xCategories, yCategories];
    void render(displayed, marker);
  }
</script>

<div class="chart" style:min-height={height + 'px'} aria-label={summary}>
  <div bind:this={container}></div>
  {#if !hasData}<p class="empty-state">
      No observations in the selected window. Choose another date or a longer history.
    </p>{:else if failure}<p class="empty-state">{failure}</p>{/if}
</div>
<p class="chart-summary">{summary}</p>
