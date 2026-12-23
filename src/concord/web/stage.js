// The signature stage: a dark space with glowing wireframes, light that travels, and a floor that ripples.
// Shared by regdoc-rag and concord. Each project builds its own scene on top of it.
import * as T from "./vendor/three-kit.js";
export { T };

export const HUE = { void: 0x060918, hull: 0x0d1433, wire: 0x4a63b8, ice: 0x8fd8ff, amber: 0xffb938, violet: 0xb294ff, red: 0xff4358, green: 0x57f0b5, mark: 0xffe680 };
export const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
export const ease = (from, to, dt, speed) => from + (to - from) * (1 - Math.exp(-dt * speed));

function glow() {
  const c = document.createElement("canvas"); c.width = c.height = 64;
  const g = c.getContext("2d"), r = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  r.addColorStop(0, "#fff"); r.addColorStop(0.25, "rgba(255,255,255,.7)"); r.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = r; g.fillRect(0, 0, 64, 64);
  return new T.CanvasTexture(c);
}

export class Stage {
  /** `fit` is how wide and tall the subject is, so the camera can keep all of it in view. `tilt` is the camera height angle. */
  constructor(host, { fit, tilt = 0.5, look = [0, 0, 0], floor = 0 }) {
    this.host = host; this.fit = fit; this.tilt = tilt; this.look = new T.Vector3(...look); this.aim = this.look.clone(); this.zoom = 1; this.closeness = 1;
    this.canvas = document.createElement("canvas"); this.labels = document.createElement("div"); this.labels.className = "tags"; host.append(this.canvas, this.labels);
    this.renderer = new T.WebGLRenderer({ canvas: this.canvas, antialias: true, powerPreference: "high-performance" });
    this.scene = new T.Scene(); this.scene.background = new T.Color(HUE.void); this.scene.fog = new T.FogExp2(HUE.void, 0.02);
    this.camera = new T.PerspectiveCamera(38, 1, 0.1, 160);
    this.scene.add(new T.HemisphereLight(0x9db8ff, 0x0a0f28, 1.6));
    const key = new T.DirectionalLight(0xffffff, 1.4); key.position.set(-6, 10, 6); this.scene.add(key);
    this.glow = glow(); this.frames = []; this.tags = []; this.beams = []; this.pointer = new T.Vector2(); this.sharpness = 1.75; this.pace = { n: 0, t: 0 };
    this.addFloor(floor); this.addDust(); this.addTrails();
    this.composer = new T.EffectComposer(this.renderer);
    this.composer.addPass(new T.RenderPass(this.scene, this.camera));
    this.composer.addPass(new T.UnrealBloomPass(new T.Vector2(1, 1), 0.85, 0.6, 0.12));
    this.composer.addPass(new T.OutputPass());
    new ResizeObserver(() => this.resize()).observe(host);
    addEventListener("pointermove", (e) => { if (e.pointerType === "mouse") this.pointer.set((e.clientX / innerWidth) * 2 - 1, (e.clientY / innerHeight) * 2 - 1); });
    this.timer = new T.Timer(); this.resize(); requestAnimationFrame((t) => this.tick(t));
  }

  addFloor(y) {
    const nx = 130, nz = 100, at = new Float32Array(nx * nz * 3);
    for (let i = 0; i < nx * nz; i++) at.set([((i % nx) - nx / 2) * 0.38, y, (Math.floor(i / nx) - nz / 2) * 0.38], i * 3);
    this.floor = new T.ShaderMaterial({
      transparent: true, depthWrite: false, blending: T.AdditiveBlending,
      uniforms: { uTime: { value: 0 }, uShock: { value: 99 }, uHue: { value: new T.Color(HUE.ice) }, uScale: { value: 1 } },
      vertexShader: `uniform float uTime, uShock, uScale; varying float vWave; varying float vFade;
        void main() { vec3 p = position; float d = length(p.xz); vWave = exp(-pow((d - uShock * 11.0) * 0.55, 2.0)) * exp(-uShock * 0.75);
          p.y += vWave * 1.4 + sin(p.x * 0.5 + uTime * 0.7) * cos(p.z * 0.45 + uTime * 0.5) * 0.08; vFade = smoothstep(24.0, 5.0, d);
          vec4 m = modelViewMatrix * vec4(p, 1.0); gl_PointSize = uScale * (34.0 + vWave * 60.0) / -m.z; gl_Position = projectionMatrix * m; }`,
      fragmentShader: `uniform vec3 uHue; varying float vWave; varying float vFade;
        void main() { float r = length(gl_PointCoord - 0.5); if (r > 0.5) discard;
          gl_FragColor = vec4(mix(vec3(0.12, 0.24, 0.75), uHue, clamp(vWave * 1.6, 0.0, 1.0)), (0.7 + vWave) * vFade * smoothstep(0.5, 0.2, r)); }`,
    });
    this.scene.add(new T.Points(new T.BufferGeometry().setAttribute("position", new T.BufferAttribute(at, 3)), this.floor));
  }

  addDust() {
    const at = new Float32Array(400 * 3);
    for (let i = 0; i < 400; i++) at.set([(Math.random() - 0.5) * 70, (Math.random() - 0.25) * 36, -14 - Math.random() * 26], i * 3);
    this.scene.add(new T.Points(new T.BufferGeometry().setAttribute("position", new T.BufferAttribute(at, 3)),
      new T.PointsMaterial({ size: 0.14, map: this.glow, color: 0x7f92d8, transparent: true, opacity: 0.75, depthWrite: false, fog: false })));
  }

  addTrails() {
    this.maxBeams = 40; this.tail = 14;
    const g = new T.BufferGeometry();
    for (const name of ["position", "color"]) g.setAttribute(name, new T.BufferAttribute(new Float32Array(this.maxBeams * this.tail * 3), 3).setUsage(T.DynamicDrawUsage));
    this.trails = new T.Points(g, new T.PointsMaterial({ size: 0.6, map: this.glow, vertexColors: true, transparent: true, depthWrite: false, blending: T.AdditiveBlending }));
    this.trails.frustumCulled = false; this.scene.add(this.trails);
  }

  /** Ripples the floor once, in the given colour. */
  ripple(hue) { if (calm) return; this.floor.uniforms.uShock.value = 0; this.floor.uniforms.uHue.value.set(hue); }

  /** Sends one point of light along a curve. Resolves when it arrives. */
  send(curve, hue, seconds = 0.8, delay = 0) {
    return new Promise((arrived) => { if (this.beams.length >= this.maxBeams || calm) return arrived(); this.beams.push({ curve, hue: new T.Color(hue), seconds, t: -delay / seconds, arrived }); });
  }

  /** A solid shape with glowing edges. Pass a shared `wire` material to recolour several at once. */
  solid(geometry, wire, y = 0, hull = null) {
    const g = new T.Group();
    g.add(new T.Mesh(geometry, hull ?? this.hull()), new T.LineSegments2(new T.LineSegmentsGeometry().fromEdgesGeometry(new T.EdgesGeometry(geometry, 20)), wire));
    g.position.y = y; return g;
  }
  hull() { return new T.MeshStandardMaterial({ color: HUE.hull, roughness: 0.35, metalness: 0.6, emissive: 0x16246a, emissiveIntensity: 0.55 }); }
  wire(hue, width = 2.1) { return new T.LineMaterial({ color: hue, transparent: true, linewidth: width }); }
  halo(hue, size, opacity = 0.35) {
    const s = new T.Sprite(new T.SpriteMaterial({ map: this.glow, color: hue, transparent: true, opacity, blending: T.AdditiveBlending, depthWrite: false })); s.scale.setScalar(size); return s;
  }

  /** An HTML label that follows a point. `at` returns a Vector3, or null to hide it. */
  tag(text, at, cls = "") { const el = document.createElement("span"); el.className = "tag " + cls; el.textContent = text; this.labels.append(el); const tag = { el, at }; this.tags.push(tag); return tag; }
  untag(tag) { tag.el.remove(); this.tags = this.tags.filter((t) => t !== tag); }

  resize() {
    const w = this.host.clientWidth, h = this.host.clientHeight; if (!w || !h) return;
    const ratio = Math.min(devicePixelRatio, this.sharpness);
    this.renderer.setPixelRatio(ratio); this.renderer.setSize(w, h, false); this.composer.setPixelRatio(ratio); this.composer.setSize(w, h);
    this.camera.aspect = w / h; this.camera.updateProjectionMatrix(); this.floor.uniforms.uScale.value = ratio * (h / 800);
    this.reach = Math.max((this.fit[0] * h) / w, this.fit[1]) / (2 * Math.tan(T.MathUtils.degToRad(19))); this.scene.fog.density = 0.45 / this.reach;
  }

  tick(now) {
    requestAnimationFrame((t) => this.tick(t)); this.timer.update(now);
    if (document.hidden || !this.host.clientWidth) return;
    const dt = Math.min(this.timer.getDelta(), 0.05), t = this.timer.getElapsed(), u = this.floor.uniforms;
    if ((this.pace.t += dt) && ++this.pace.n && this.pace.t > 2) { // trade sharpness for smoothness on slower machines
      if (this.pace.n / this.pace.t < 45 && this.sharpness > 0.8) { this.sharpness = Math.min(this.sharpness, devicePixelRatio) - 0.25; this.resize(); }
      this.pace = { n: 0, t: 0 };
    }
    u.uTime.value = calm ? 0 : t; u.uShock.value += dt;
    for (const f of this.frames) f(t, dt);
    this.moveBeams(dt);
    this.look.lerp(this.aim, 1 - Math.exp(-dt * 2)); this.zoom = ease(this.zoom, this.closeness, dt, 1.6);
    const a = calm ? 0.1 : 0.1 + Math.sin(t * 0.09) * 0.14 + this.pointer.x * 0.09, up = this.tilt - (calm ? 0 : this.pointer.y * 0.05), r = this.reach * this.zoom;
    this.camera.position.set(this.look.x + Math.sin(a) * Math.cos(up) * r, this.look.y + Math.sin(up) * r, this.look.z + Math.cos(a) * Math.cos(up) * r); this.camera.lookAt(this.look);
    this.composer.render(); this.placeTags();
  }

  moveBeams(dt) {
    const at = this.trails.geometry.attributes.position, tint = this.trails.geometry.attributes.color, p = new T.Vector3();
    const done = this.beams.filter((b) => (b.t += dt / b.seconds) >= 1.35);
    for (let i = 0; i < this.maxBeams; i++) for (let k = 0; k < this.tail; k++) {
      const b = this.beams[i], u = b ? b.t - k * 0.024 : -1, j = i * this.tail + k;
      if (u < 0 || u > 1) { at.setXYZ(j, 0, -90, 0); continue; }
      b.curve.getPoint(u, p); at.setXYZ(j, p.x, p.y, p.z);
      const f = (1 - k / this.tail) ** 1.5; tint.setXYZ(j, b.hue.r * f, b.hue.g * f, b.hue.b * f);
    }
    at.needsUpdate = tint.needsUpdate = true;
    for (const b of this.beams) if (b.t >= 1 && b.arrived) { b.arrived(); b.arrived = null; }
    if (done.length) this.beams = this.beams.filter((b) => !done.includes(b));
  }

  placeTags() {
    const w = this.host.clientWidth, h = this.host.clientHeight;
    for (const { el, at } of this.tags) {
      const p = at(); el.hidden = !p; if (!p) continue;
      const q = p.clone().project(this.camera);
      el.style.transform = `translate(${((q.x + 1) / 2) * w}px, ${((1 - q.y) / 2) * h}px) translate(-50%, 0)`;
    }
  }
}

/** Runs `build` if this browser can draw 3D. Otherwise the page works as it is, without the scene. */
export function open(host, build) { try { return build(host); } catch (e) { console.info("3D scene unavailable:", e.message); host.hidden = true; return null; } }
