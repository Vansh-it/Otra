<script lang="ts">
  import { onMount } from 'svelte';
  import type { Crisis } from '../../types';
  import type Highcharts from 'highcharts';
  export let events: Crisis[];
  export let selected = 'global-financial-crisis';
  export let onselect: (id: string) => void = () => {};
  export let transmission = false;
  let container: HTMLDivElement;
  let chart: Highcharts.Chart | undefined;
  let ready = false;
  let error = '';
  let generation = 0;
  async function render() {
    const gen = ++generation;
    try {
      const H = (await import('highcharts')).default;
      await import('highcharts/modules/map');
      await import('highcharts/modules/accessibility');
      const topology = (await import('@highcharts/map-collection/custom/world.topo.json')).default;
      if (gen !== generation) return;
      const event = events.find((e) => e.id === selected);
      const routes =
        event && transmission
          ? [
              {
                geometry: {
                  type: 'LineString',
                  coordinates: [
                    [event.lon, event.lat],
                    [-0.1, 51.5],
                    [8.6, 50],
                    [139.7, 35.7],
                  ],
                },
              },
            ]
          : [];
      chart?.destroy();
      chart = H.mapChart(container, {
        chart: {
          map: topology,
          backgroundColor: '#17272e',
          height: 460,
          spacing: [10, 10, 10, 10],
          style: { fontFamily: 'IBM Plex Sans, sans-serif' },
        },
        responsive: { rules: [{ condition: { maxWidth: 600 }, chartOptions: { chart: { height: 350 } } }] },
        title: { text: undefined },
        credits: { enabled: false },
        legend: { enabled: false },
        mapNavigation: {
          enabled: true,
          enableMouseWheelZoom: false,
          buttonOptions: {
            alignTo: 'spacingBox',
            verticalAlign: 'bottom',
            theme: { fill: '#273a43', stroke: '#587079', style: { color: '#f0e8d8' } },
          },
        },
        mapView: { projection: { name: 'EqualEarth' }, padding: 12 },
        tooltip: {
          backgroundColor: '#f4f1e9',
          borderWidth: 0,
          pointFormat: '<b>{point.name}</b><br/>{point.custom.date} · {point.custom.severity}',
        },
        accessibility: {
          description:
            'World map of financial crises. Select an event marker, or use the synchronized event index below.',
        },
        plotOptions: { series: { animation: false } },
        series: [
          {
            type: 'map',
            mapData: topology,
            nullColor: '#344850',
            borderColor: '#617079',
            borderWidth: 0.5,
            enableMouseTracking: false,
          },
          { type: 'mapline', data: routes, color: '#cfab74', lineWidth: 2, enableMouseTracking: false },
          {
            type: 'mappoint',
            name: 'Historical events',
            data: events.map((e, i) => ({
              id: e.id,
              name: e.title,
              lon: e.lon + (i % 3) * 1.8,
              lat: e.lat + (i % 2) * 1.5,
              color: e.id === selected ? '#ebc283' : e.tier === 1 ? '#c27970' : '#91afb4',
              marker: {
                radius: e.id === selected ? 9 : e.tier === 1 ? 6 : 4.5,
                lineWidth: 2,
                lineColor: '#17272e',
              },
              custom: { date: e.start, severity: e.severity },
            })),
            dataLabels: { enabled: false },
            point: {
              events: {
                click: function () {
                  onselect(this.options.id!);
                },
              },
            },
          },
        ],
      } as Highcharts.Options);
      error = '';
    } catch {
      error = 'The geographic layer could not load. Select an event from the synchronized index below.';
    }
  }
  onMount(() => {
    ready = true;
    return () => {
      generation++;
      chart?.destroy();
    };
  });
  $: if (ready && events && selected && typeof transmission === 'boolean') {
    void render();
  }
</script>

<div
  class="world-canvas"
  bind:this={container}
  role="img"
  aria-label="Interactive world map of historical financial events"
></div>
{#if error}<p class="empty-state">{error}</p>{/if}
<div class="map-legend">
  <span><i class="systemic"></i>Systemic</span><span><i></i>High severity</span><span
    ><i class="selected"></i>Selected</span
  ><span>+ / − Zoom · Drag to pan</span>
</div>
<p class="map-credit">Geography: Natural Earth via Highcharts Maps · Events: OTRA historical index</p>

<style>
  .world-canvas {
    height: 460px;
    min-width: 0;
    background: #17272e;
  }
  .map-legend {
    display: flex;
    justify-content: flex-start;
    flex-wrap: wrap;
    gap: 22px;
    padding: 14px 20px;
    font-size: 0.6875rem;
    background: #17272e;
    color: #c5d1d0;
  }
  .map-legend span {
    display: flex;
    align-items: center;
    gap: 7px;
  }
  .map-legend i {
    display: inline-block;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #91afb4;
  }
  .map-legend i.systemic {
    background: #c27970;
    width: 10px;
    height: 10px;
  }
  .map-legend i.selected {
    background: #ebc283;
    width: 11px;
    height: 11px;
  }
  .map-credit {
    font-size: 0.625rem;
    color: var(--muted);
    margin: 10px 0;
  }
  @media (max-width: 720px) {
    .world-canvas {
      height: 350px;
    }
    .map-legend {
      gap: 12px;
      padding: 12px;
    }
    .world-canvas :global(.highcharts-container) {
      max-height: 350px;
    }
  }
</style>
