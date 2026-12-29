<script lang="ts">
  import { onMount } from 'svelte';

  /**
   * OTRA hero intelligence sphere.
   * A lightweight Canvas 2D particle network: points on a sphere, fine
   * connections, orbital paths, a few illuminated nodes. No WebGL dependency.
   * Pauses when off-screen or hidden and respects prefers-reduced-motion.
   */
  interface Node {
    x: number;
    y: number;
    z: number;
    size: number;
    tone: number;
    phase: number;
  }

  let host: HTMLDivElement;
  let canvas: HTMLCanvasElement;
  let width = 0;
  let height = 0;
  let raf = 0;
  let running = false;

  onMount(() => {
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    let points: Node[] = [];
    let links: [number, number][] = [];
    let pointerX = 0;
    let pointerY = 0;
    let tiltX = 0;
    let tiltY = 0;
    let start = 0;
    let visible = true;

    function build() {
      const rect = host.getBoundingClientRect();
      width = Math.max(280, rect.width);
      height = Math.max(280, rect.height);
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.width = width + 'px';
      canvas.style.height = height + 'px';
      ctx!.setTransform(dpr, 0, 0, dpr, 0, 0);

      const count = width < 520 ? 420 : 820;
      points = [];
      const golden = Math.PI * (3 - Math.sqrt(5));
      for (let i = 0; i < count; i++) {
        const y = 1 - (i / (count - 1)) * 2;
        const r = Math.sqrt(Math.max(0, 1 - y * y));
        const theta = golden * i;
        points.push({
          x: Math.cos(theta) * r,
          y,
          z: Math.sin(theta) * r,
          size: Math.random() * 1.5 + 0.7,
          tone: Math.random() < 0.13 ? 1 : Math.random() < 0.1 ? 2 : 0,
          phase: Math.random() * Math.PI * 2,
        });
      }

      // Precompute short connections between nearby surface points.
      links = [];
      const maxDist = 0.24;
      for (let i = 0; i < points.length && links.length < 700; i++) {
        const a = points[i];
        for (let j = i + 1; j < Math.min(points.length, i + 38); j++) {
          const b = points[j];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const dz = a.z - b.z;
          if (dx * dx + dy * dy + dz * dz < maxDist * maxDist) links.push([i, j]);
        }
      }
    }

    function draw(now: number) {
      if (!ctx) return;
      const t = (now - start) / 1000;
      const cx = width / 2;
      const cy = height / 2;
      const radius = Math.min(width, height) * 0.34;
      ctx.clearRect(0, 0, width, height);

      // Ambient radial light
      const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius * 2.2);
      glow.addColorStop(0, 'rgba(172,141,81,0.11)');
      glow.addColorStop(0.45, 'rgba(127,45,67,0.07)');
      glow.addColorStop(1, 'rgba(23,39,46,0)');
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, width, height);

      // Orbital paths
      const orbitAlpha = reduced.matches ? 0.22 : 0.18 + Math.sin(t * 0.4) * 0.04;
      ctx.save();
      ctx.translate(cx, cy);
      for (let o = 0; o < 3; o++) {
        ctx.save();
        ctx.rotate(((o * 60 + t * (o === 1 ? -5 : 4)) * Math.PI) / 180);
        ctx.beginPath();
        ctx.ellipse(0, 0, radius * (1.28 + o * 0.1), radius * (0.34 + o * 0.05), 0, 0, Math.PI * 2);
        ctx.strokeStyle = o === 1 ? `rgba(172,141,81,${orbitAlpha})` : `rgba(231,231,223,${orbitAlpha * 0.65})`;
        ctx.lineWidth = 0.8;
        ctx.stroke();
        // Moving orbital marker
        const angle = (reduced.matches ? 0.6 + o : ((t * (0.18 + o * 0.05) + o * 2) % 1) * Math.PI * 2);
        const ox = Math.cos(angle) * radius * (1.28 + o * 0.1);
        const oy = Math.sin(angle) * radius * (0.34 + o * 0.05);
        ctx.beginPath();
        ctx.arc(ox, oy, 1.8, 0, Math.PI * 2);
        ctx.fillStyle = o === 1 ? 'rgba(216,189,138,0.9)' : 'rgba(231,231,223,0.65)';
        ctx.fill();
        ctx.restore();
      }
      ctx.restore();

      // Pointer influence
      const targetTiltX = pointerY * 0.22;
      const targetTiltY = pointerX * 0.3;
      tiltX += (targetTiltX - tiltX) * 0.045;
      tiltY += (targetTiltY - tiltY) * 0.045;

      const ry = reduced.matches ? 0.5 : t * 0.085 + tiltY;
      const rx = 0.28 + tiltX;
      const cosY = Math.cos(ry);
      const sinY = Math.sin(ry);
      const cosX = Math.cos(rx);
      const sinX = Math.sin(rx);

      const projected = new Array<{ x: number; y: number; z: number; persp: number }>(points.length);
      const cosT = Math.cos(ry);
      const sinT = Math.sin(ry);
      // Rotate a small basis so the ring tilts with the pointer.
      void cosT;
      void sinT;

      for (let i = 0; i < points.length; i++) {
        const p = points[i];
        // Rotate around Y
        let x = p.x * cosY - p.z * sinY;
        let z = p.x * sinY + p.z * cosY;
        // Rotate around X
        let y = p.y * cosX - z * sinX;
        z = p.y * sinX + z * cosX;
        const persp = 1 / (1 - z * 0.28);
        projected[i] = {
          x: cx + x * radius * persp,
          y: cy + y * radius * persp,
          z,
          persp,
        };
      }

      // Connections
      ctx.lineWidth = 0.55;
      for (const [a, b] of links) {
        const pa = projected[a];
        const pb = projected[b];
        const depth = (pa.z + pb.z) / 2;
        if (depth < -0.4) continue;
        const alpha = Math.max(0.015, (depth + 1) * 0.075);
        ctx.strokeStyle = `rgba(216,189,138,${alpha})`;
        ctx.beginPath();
        ctx.moveTo(pa.x, pa.y);
        ctx.lineTo(pb.x, pb.y);
        ctx.stroke();
      }

      // Nodes
      const appear = reduced.matches ? 1 : Math.min(1, t / 1.8);
      for (let i = 0; i < points.length; i++) {
        const p = points[i];
        const q = projected[i];
        if (q.z < -0.55) continue;
        const depth = (q.z + 1) / 2;
        const pulse = reduced.matches ? 0.7 : 0.62 + Math.sin(t * 1.4 + p.phase) * 0.3;
        let fill: string;
        if (p.tone === 1) fill = `rgba(196,84,110,${(0.35 + depth * 0.55) * appear})`;
        else if (p.tone === 2) fill = `rgba(224,188,122,${(0.4 + depth * 0.6) * pulse * appear})`;
        else fill = `rgba(231,231,223,${(0.16 + depth * 0.55) * appear})`;
        const size = p.size * (0.65 + depth * 0.9) * (p.tone === 2 ? 1.25 + pulse * 0.35 : 1);
        ctx.beginPath();
        ctx.arc(q.x, q.y, size, 0, Math.PI * 2);
        ctx.fillStyle = fill;
        ctx.fill();
      }

      // A few bright data nodes on the near face
      if (appear > 0.6) {
        const markers = [0.12, 0.38, 0.64, 0.86];
        for (let m = 0; m < markers.length; m++) {
          const idx = Math.floor(points.length * markers[m]);
          const q = projected[idx];
          if (!q || q.z < 0) continue;
          const beat = reduced.matches ? 0.5 : (Math.sin(t * 0.9 + m * 1.7) + 1) / 2;
          ctx.beginPath();
          ctx.arc(q.x, q.y, 5 + beat * 7, 0, Math.PI * 2);
          ctx.strokeStyle = m % 2 ? `rgba(196,84,110,${0.18 + beat * 0.25})` : `rgba(216,189,138,${0.16 + beat * 0.24})`;
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.beginPath();
          ctx.arc(q.x, q.y, 2.2, 0, Math.PI * 2);
          ctx.fillStyle = m % 2 ? '#d16a84' : '#e0bc7a';
          ctx.fill();
        }
      }
    }

    function loop(now: number) {
      if (!running) return;
      draw(now);
      raf = requestAnimationFrame(loop);
    }

    function play() {
      if (running || reduced.matches) return;
      running = true;
      raf = requestAnimationFrame(loop);
    }
    function stop() {
      running = false;
      cancelAnimationFrame(raf);
    }

    build();
    start = performance.now();
    // Draw an immediate frame so the sphere is present before the first RAF.
    draw(start);
    if (!reduced.matches) play();

    const ro = new ResizeObserver(() => {
      build();
      if (reduced.matches) draw(performance.now());
    });
    ro.observe(host);

    const io = new IntersectionObserver(
      (entries) => {
        visible = entries[0]?.isIntersecting ?? true;
        if (visible && !document.hidden) play();
        else stop();
      },
      { threshold: 0.05 },
    );
    io.observe(host);

    const onVisibility = () => {
      if (document.hidden) stop();
      else if (visible) play();
    };
    document.addEventListener('visibilitychange', onVisibility);

    const onMove = (e: PointerEvent) => {
      const rect = host.getBoundingClientRect();
      pointerX = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
      pointerY = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
    };
    const onLeave = () => {
      pointerX = 0;
      pointerY = 0;
    };
    host.addEventListener('pointermove', onMove);
    host.addEventListener('pointerleave', onLeave);

    const onMotion = () => {
      stop();
      if (reduced.matches) draw(performance.now());
      else play();
    };
    reduced.addEventListener('change', onMotion);

    return () => {
      stop();
      ro.disconnect();
      io.disconnect();
      document.removeEventListener('visibilitychange', onVisibility);
      host.removeEventListener('pointermove', onMove);
      host.removeEventListener('pointerleave', onLeave);
      reduced.removeEventListener('change', onMotion);
    };
  });
</script>

<div class="hero-sphere" bind:this={host} aria-hidden="true">
  <canvas bind:this={canvas}></canvas>
</div>

<style>
  .hero-sphere {
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 340px;
  }
  canvas {
    display: block;
    width: 100%;
    height: 100%;
  }
</style>
