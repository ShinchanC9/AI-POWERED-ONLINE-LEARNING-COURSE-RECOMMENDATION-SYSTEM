/* "Course galaxy": a WebGL scene in which every point is one real course, clustered by subject.
   Cluster sizes are the real course counts; cluster colour is the subject's real average rating
   (blue = lower, green = higher). Only the positions are a layout, seeded so they are stable.
   Loaded lazily (three.js stays out of the main bundle) and paused when off screen or hidden. */
import { useEffect, useRef, useState } from "react";
import {
  AdditiveBlending, BufferAttribute, BufferGeometry, Color, Group, LineBasicMaterial, LineSegments,
  PerspectiveCamera, Points, Scene, ShaderMaterial, Vector3, WebGLRenderer,
} from "three";
import { prefersReducedMotion } from "../motion";

export interface GalaxyDomain {
  slug: string;
  name: string;
  courses: number;
  avg_rating: number | null;
}

const BLUE = new Color("#3d7bff");
const GREEN = new Color("#2fd37a");
const GREY = new Color("#6b727c");

function seeded(seed: number) { // mulberry32
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const hash = (s: string) => [...s].reduce((h, c) => (Math.imul(h, 31) + c.charCodeAt(0)) | 0, 7);

const VERT = /* glsl */ `
  uniform float uProgress; uniform float uTime; uniform float uPixelRatio; uniform float uSize;
  attribute vec3 aColor; attribute float aSeed;
  varying vec3 vColor; varying float vDepth;
  void main() {
    vec3 pos = position;
    pos += 0.035 * vec3(sin(uTime * 0.6 + aSeed * 6.283), cos(uTime * 0.5 + aSeed * 12.0), sin(uTime * 0.4 + aSeed * 3.1));
    vec4 mv = modelViewMatrix * vec4(pos, 1.0);
    gl_Position = projectionMatrix * mv;
    gl_PointSize = uSize * uPixelRatio * (0.55 + aSeed * 0.9) * (9.0 / -mv.z);
    vColor = aColor;
    vDepth = smoothstep(15.0, 5.0, -mv.z) * min(1.0, uProgress * 1.6);
  }`;
const FRAG = /* glsl */ `
  varying vec3 vColor; varying float vDepth;
  void main() {
    float d = length(gl_PointCoord - 0.5);
    if (d > 0.5) discard;
    float core = smoothstep(0.5, 0.0, d);
    gl_FragColor = vec4(vColor, core * core * (0.28 + 0.72 * vDepth));
  }`;

export default function CourseGalaxy({ domains, mode = "hero" }: { domains: GalaxyDomain[]; mode?: "hero" | "ambient" }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);
  const [paused, setPaused] = useState(false);
  const pausedRef = useRef(false);
  const control = useRef<{ start: () => void; stop: () => void } | null>(null);
  const togglePause = () => {
    pausedRef.current = !pausedRef.current;
    setPaused(pausedRef.current);
    if (pausedRef.current) control.current?.stop();
    else control.current?.start();
  };
  const total = domains.reduce((s, d) => s + d.courses, 0);
  const rated = domains.filter((d) => d.avg_rating !== null);
  const lo = Math.min(...rated.map((d) => d.avg_rating as number));
  const hi = Math.max(...rated.map((d) => d.avg_rating as number));

  useEffect(() => {
    const host = wrap.current;
    if (!host || domains.length === 0) return;
    let renderer: WebGLRenderer;
    try {
      renderer = new WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
    } catch {
      setFailed(true);
      return;
    }
    const reduce = prefersReducedMotion();
    const ambient = mode === "ambient";
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(0x000000, 0);
    renderer.domElement.setAttribute("aria-hidden", "true");
    host.prepend(renderer.domElement);

    const scene = new Scene();
    const camera = new PerspectiveCamera(48, 1, 0.1, 100);
    camera.position.set(0, 0.6, ambient ? 10.5 : 9.2);
    const group = new Group();
    if (!reduce) group.scale.setScalar(0.02);
    scene.add(group);

    // Cluster centres on a Fibonacci sphere; spread grows with the subject's size.
    const maxN = Math.max(...domains.map((d) => d.courses));
    const centres = domains.map((_, i) => {
      const y = 1 - (2 * (i + 0.5)) / domains.length;
      const r = Math.sqrt(1 - y * y);
      const phi = i * Math.PI * (3 - Math.sqrt(5));
      return new Vector3(Math.cos(phi) * r, y * 0.78, Math.sin(phi) * r).multiplyScalar(3.1);
    });

    const pos = new Float32Array(total * 3);
    const col = new Float32Array(total * 3);
    const seeds = new Float32Array(total);
    let k = 0;
    domains.forEach((d, i) => {
      const rnd = seeded(hash(d.slug));
      const spread = 0.32 + 0.95 * Math.sqrt(d.courses / maxN);
      const t = d.avg_rating === null || hi === lo ? null : (d.avg_rating - lo) / (hi - lo);
      const base = t === null ? GREY : BLUE.clone().lerp(GREEN, t);
      for (let j = 0; j < d.courses; j++, k++) {
        // Gaussian-ish blob: sum of uniforms, denser at the centre
        const g = () => (rnd() + rnd() + rnd() - 1.5) / 1.5;
        pos[k * 3] = centres[i].x + g() * spread;
        pos[k * 3 + 1] = centres[i].y + g() * spread * 0.8;
        pos[k * 3 + 2] = centres[i].z + g() * spread;
        const shade = 0.78 + rnd() * 0.4;
        col[k * 3] = base.r * shade; col[k * 3 + 1] = base.g * shade; col[k * 3 + 2] = base.b * shade;
        seeds[k] = rnd();
      }
    });
    const geo = new BufferGeometry();
    geo.setAttribute("position", new BufferAttribute(pos, 3));
    geo.setAttribute("aColor", new BufferAttribute(col, 3));
    geo.setAttribute("aSeed", new BufferAttribute(seeds, 1));
    const mat = new ShaderMaterial({
      vertexShader: VERT, fragmentShader: FRAG, transparent: true, depthWrite: false, blending: AdditiveBlending,
      uniforms: {
        uProgress: { value: reduce ? 1 : 0 }, uTime: { value: 0 },
        uPixelRatio: { value: renderer.getPixelRatio() }, uSize: { value: ambient ? 3.2 : 4.2 },
      },
    });
    group.add(new Points(geo, mat));

    // Faint links from each subject to its two nearest neighbours: the "graph" behind the catalogue.
    const linkPos: number[] = [];
    centres.forEach((c, i) => {
      centres.map((o, j) => ({ j, d: c.distanceTo(o) })).filter((x) => x.j !== i)
        .sort((a, b) => a.d - b.d).slice(0, 2)
        .forEach(({ j }) => { if (i < j) linkPos.push(c.x, c.y, c.z, centres[j].x, centres[j].y, centres[j].z); });
    });
    const linkGeo = new BufferGeometry();
    linkGeo.setAttribute("position", new BufferAttribute(new Float32Array(linkPos), 3));
    const linkMat = new LineBasicMaterial({ color: 0x3a4458, transparent: true, opacity: ambient ? 0.18 : 0.3 });
    group.add(new LineSegments(linkGeo, linkMat));

    // HTML labels (hero only), positioned each frame; they fade out as a subject turns away.
    const labels = ambient ? [] : domains.map((d) => {
      const el = document.createElement("div");
      el.className = "galaxy-label";
      el.setAttribute("aria-hidden", "true");
      const b = document.createElement("b");
      b.textContent = d.name;
      el.append(b, ` ${d.courses.toLocaleString()}`);
      host.append(el);
      return el;
    });

    let w = 1, h = 1;
    const resize = () => {
      w = Math.max(1, host.clientWidth); h = Math.max(1, host.clientHeight);
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      draw();
    };
    const target = { x: 0, y: 0 };
    const onPointer = (e: PointerEvent) => {
      const r = host.getBoundingClientRect();
      target.x = ((e.clientX - r.left) / r.width - 0.5) * 0.5;
      target.y = ((e.clientY - r.top) / r.height - 0.5) * 0.3;
    };
    const v = new Vector3();
    const draw = () => {
      renderer.render(scene, camera);
      labels.forEach((el, i) => {
        v.copy(centres[i]).applyMatrix4(group.matrixWorld);
        const depth = v.z; // toward the camera is positive
        v.project(camera);
        const x = (v.x * 0.5 + 0.5) * w, y = (-v.y * 0.5 + 0.5) * h;
        const front = Math.min(1, Math.max(0, (depth + 0.6) / 2.2));
        el.style.transform = `translate(-50%, -50%) translate(${x.toFixed(1)}px, ${(y - 18).toFixed(1)}px)`;
        el.style.opacity = (front * (mat.uniforms.uProgress.value as number)).toFixed(2);
      });
    };

    let raf = 0, last = performance.now(), visible = true;
    const loop = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const u = mat.uniforms;
      u.uTime.value = (u.uTime.value as number) + dt;
      if ((u.uProgress.value as number) < 1) {
        // Intro: the whole scene (points, links, label anchors) expands from the centre together.
        u.uProgress.value = Math.min(1, (u.uProgress.value as number) + dt / 1.8);
        group.scale.setScalar(0.02 + 0.98 * (1 - Math.pow(1 - (u.uProgress.value as number), 3)));
      }
      group.rotation.y += dt * (ambient ? 0.035 : 0.07);
      group.rotation.x += (target.y - group.rotation.x) * 0.04;
      camera.position.x += (target.x * 2 - camera.position.x) * 0.04;
      camera.lookAt(0, 0, 0);
      draw();
      raf = requestAnimationFrame(loop);
    };
    const start = () => {
      if (!raf && visible && !document.hidden && !reduce && !pausedRef.current) { last = performance.now(); raf = requestAnimationFrame(loop); }
    };
    const stop = () => { cancelAnimationFrame(raf); raf = 0; };
    control.current = { start, stop };

    const ro = new ResizeObserver(resize);
    ro.observe(host);
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible) start(); else stop(); });
    io.observe(host);
    const onVis = () => (document.hidden ? stop() : start());
    document.addEventListener("visibilitychange", onVis);
    if (!reduce) host.addEventListener("pointermove", onPointer);
    resize();
    start();

    return () => {
      stop();
      control.current = null;
      ro.disconnect();
      io.disconnect();
      document.removeEventListener("visibilitychange", onVis);
      host.removeEventListener("pointermove", onPointer);
      labels.forEach((el) => el.remove());
      geo.dispose(); mat.dispose(); linkGeo.dispose(); linkMat.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [domains, mode, total, lo, hi]);

  const best = rated.length ? rated.reduce((a, b) => ((b.avg_rating ?? 0) > (a.avg_rating ?? 0) ? b : a)) : null;
  return (
    <div
      ref={wrap}
      className="galaxy"
      role="img"
      aria-label={`3D map of ${total.toLocaleString()} courses in ${domains.length} subjects${best ? `; highest average rating: ${best.name} (${best.avg_rating})` : ""}`}
    >
      {failed && <div className="galaxy-fallback">3D view needs WebGL</div>}
      {!failed && !prefersReducedMotion() && (
        <button type="button" className="galaxy-pause" aria-pressed={paused} onClick={togglePause}>
          {paused ? "Play" : "Pause"}<span className="sr-only"> 3D animation</span>
        </button>
      )}
      {mode === "hero" && rated.length > 1 && (
        <div className="galaxy-legend" aria-hidden="true">
          <span>Avg rating {lo.toFixed(2)}</span>
          <span className="ramp" />
          <span>{hi.toFixed(2)}</span>
        </div>
      )}
    </div>
  );
}
