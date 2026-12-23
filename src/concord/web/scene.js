// The platform as a machine. A request travels the ring from one component to the next and stops at the gate.
// The bar only lifts when a person approves, and only then does anything reach the database.
import { calm, ease, HUE, Stage, T } from "./stage.js";

const RX = 7.7, RZ = 7, SPAN = Math.PI * 1.14, WHERE = [0, 0.19, 0.35, 0.5, 0.65, 0.81, 1]; // an arch, open towards the viewer
// Position on the ring, in the order the workflow visits them
const STOPS = [["mnemosyne", "memory"], ["regdoc", "regulations"], ["covenant", "agents"], ["quarantine", "sandbox"], ["thrift", "report"], ["tollgate", "approval gate"], ["pgmcp", "database"]];
const LOOK = { idle: [HUE.wire, 0.55, 0], done: [HUE.ice, 0.9, 0.1], working: [HUE.amber, 1.5, 0.45], waiting: [HUE.amber, 1.7, 0.55], stopped: [HUE.red, 1.5, 0.45], written: [HUE.green, 1.5, 0.5], shown: [HUE.ice, 1.5, 0.4] };

export function build(host) {
  const stage = new Stage(host, { fit: [21.5, 13], tilt: 0.6, look: [0, 0.4, -2.4] });
  const parts = new Map(), box = (...a) => new T.BoxGeometry(...a), v = new T.Vector3();
  const angle = (i) => Math.PI * 0.93 + WHERE[i] * SPAN;
  const place = (i) => new T.Vector3(Math.cos(angle(i)) * RX, 0, Math.sin(angle(i)) * RZ);

  function part(key, name, at, shapes) {
    const wire = stage.wire(HUE.wire), hull = stage.hull(), group = new T.Group(), halo = stage.halo(HUE.amber, 5, 0); halo.position.y = 1; group.add(halo);
    const made = shapes.map(([geometry, x, y, z]) => { const s = stage.solid(geometry, wire, y, hull); s.position.x = x; s.position.z = z; group.add(s); return s; });
    group.position.copy(at); stage.scene.add(group);
    const base = new T.Mesh(new T.RingGeometry(1.32, 1.38, 72), new T.MeshBasicMaterial({ color: HUE.wire, transparent: true, side: T.DoubleSide })); base.rotation.x = -Math.PI / 2; base.position.y = 0.03; group.add(base);
    const p = { key, group, wire, hull, halo, base, made, state: "idle" };
    p.tag = stage.tag(name, () => v.copy(group.position).setZ(group.position.z + 1.5)); parts.set(key, p); return p;
  }

  const shapes = {
    mnemosyne: [[new T.OctahedronGeometry(0.95), 0, 1.25, 0]],
    regdoc: [0, 1, 2, 3].map((i) => [box(1.25, 0.16, 1.55), i % 2 ? 0.1 : -0.06, 0.25 + i * 0.36, 0]),
    covenant: [0, 1, 2].map((i) => [new T.ConeGeometry(0.42, 1.25, 6), Math.sin((i / 3) * Math.PI * 2) * 0.62, 0.68, Math.cos((i / 3) * Math.PI * 2) * 0.62]),
    quarantine: [[box(1.75, 1.75, 1.75), 0, 0.95, 0], [box(0.6, 0.6, 0.6), 0, 0.95, 0]],
    thrift: [0, 1, 2, 3, 4].map((i) => [new T.CylinderGeometry(0.72 - i * 0.07, 0.72 - i * 0.07, 0.2, 28), 0, 0.2 + i * 0.32, 0]),
    tollgate: [[box(0.32, 2.4, 0.32), -1.05, 1.2, 0], [box(0.32, 2.4, 0.32), 1.05, 1.2, 0]],
    pgmcp: [0, 1, 2].map((i) => [new T.CylinderGeometry(0.82, 0.82, 0.48, 32), 0, 0.32 + i * 0.6, 0]),
  };
  STOPS.forEach(([key, name], i) => { const p = part(key, name, place(i), shapes[key]); if (key === "tollgate") p.group.rotation.y = -angle(i); });
  // The sandbox is a cage: its outer cube is only edges
  parts.get("quarantine").made[0].children[0].visible = false;

  // The gate's bar turns on one post
  const gate = parts.get("tollgate"), barWire = stage.wire(HUE.wire, 2.6), bar = stage.solid(box(2.1, 0.16, 0.16), barWire), hinge = new T.Group(); bar.position.x = 1.05; hinge.add(bar); hinge.position.set(-1.05, 1.15, 0); gate.group.add(hinge);

  // Underneath everything: the durable workflow. In the middle: the recorder that CI replays.
  const railWire = stage.wire(HUE.wire, 1.4), from = angle(0), rail = (d) => { const at = []; for (let i = 0; i < 110; i++) for (const k of [i, i + 1]) { const a = from + (k / 110) * SPAN; at.push(Math.cos(a) * (RX + d), 0.03, Math.sin(a) * (RZ + d)); } return new T.LineSegments2(new T.LineSegmentsGeometry().setPositions(at), railWire); };
  stage.scene.add(rail(-0.16), rail(0.16));
  parts.set("lazarus", { key: "lazarus", wire: railWire, state: "idle" });
  part("blackbox", "recorder", new T.Vector3(0, 0, -1.6), [[box(1.7, 0.75, 1.1), 0, 0.42, 0], [box(0.5, 0.18, 0.5), 0, 0.92, 0]]);
  const RAIL_LOOK = { idle: HUE.wire, done: HUE.ice, working: HUE.amber, shown: HUE.ice };

  // The request itself
  const orb = new T.Group(), orbWire = stage.wire(HUE.amber, 2.6), gem = stage.solid(new T.IcosahedronGeometry(0.4, 0), orbWire), orbHalo = stage.halo(HUE.amber, 2.8, 0.5); orb.add(gem, orbHalo); orb.visible = false; stage.scene.add(orb);
  const above = (i) => place(i).setY(2.75), trackTo = (a, b) => { const mid = above(a).add(above(b)).multiplyScalar(0.54).setY(3.7); return new T.QuadraticBezierCurve3(above(a), mid, above(b)); };

  const colour = new T.Color(); let spot = 0, lifted = 0, liftTo = 0, trip = null, tone = HUE.amber, run = 0, focus = null;
  stage.frames.push((t, dt) => {
    orb.scale.setScalar(focus ? 0.001 : 1); const k = 1 - Math.exp(-dt * 7);
    for (const p of parts.values()) {
      const state = focus ? (p.key === focus ? "shown" : "idle") : p.state;
      if (p.key === "lazarus") { p.wire.color.lerp(colour.set(RAIL_LOOK[state]), k); continue; }
      const [hue, glow, halo] = LOOK[state], beat = state === "waiting" && !calm ? 1 + Math.sin(t * 4) * 0.28 : 1;
      p.wire.color.lerp(colour.set(hue), k); p.base.material.color.copy(p.wire.color); p.halo.material.color.copy(p.wire.color);
      p.hull.emissiveIntensity = ease(p.hull.emissiveIntensity, glow, dt, 7); p.halo.material.opacity = ease(p.halo.material.opacity, halo * beat, dt, 6); p.base.scale.setScalar(ease(p.base.scale.x, state === "idle" || state === "done" ? 1 : 1.14 * (beat * 0.2 + 0.8), dt, 7));
    }
    barWire.color.copy(gate.wire.color); lifted = ease(lifted, liftTo, dt, 4); hinge.rotation.z = lifted * 1.35;
    if (!calm) { parts.get("mnemosyne").made[0].rotation.y = t * 0.5; parts.get("quarantine").made[1].rotation.set(t * 0.7, t * 0.9, 0); parts.get("covenant").made.forEach((m, i) => (m.position.y = 0.68 + (parts.get("covenant").state === "working" ? Math.abs(Math.sin(t * 5 + i * 1.05)) * 0.4 : 0))); }
    orbWire.color.lerp(colour.set(tone), k); orbHalo.material.color.copy(orbWire.color); gem.rotation.x += calm ? 0 : dt * 1.4; gem.rotation.y += calm ? 0 : dt * 2;
    if (trip) { trip.t = Math.min(1, trip.t + dt / trip.s); const e = trip.t * trip.t * (3 - 2 * trip.t); orb.position.copy(trip.curve.getPoint(e)); if (trip.t === 1) { const done = trip.done; trip = null; done(); } }
  });

  const pause = (ms) => new Promise((r) => setTimeout(r, calm ? 0 : ms));
  const mark = (key, state) => { const p = parts.get(key); if (p) { p.state = state; p.tag?.el.setAttribute("data-state", state); } };
  const go = (i, seconds = 0.5) => new Promise((done) => {
    if (calm || i === spot) { orb.position.copy(above(i)); spot = i; return done(); }
    const curve = trackTo(spot, i); stage.send(curve, tone, seconds * 1.3); spot = i; trip = { curve, t: 0, s: seconds, done };
  });
  const index = (key) => STOPS.findIndex(([k]) => k === key);

  return {
    start() { run++; trip = null; focus = null; for (const key of parts.keys()) mark(key, "idle"); liftTo = 0; tone = HUE.amber; spot = 0; orb.position.copy(above(0)); orb.visible = true; mark("mnemosyne", "working"); mark("lazarus", "working"); },
    /** Replays the steps of a finished response. `onStep(i)` runs as the request reaches step i. */
    async play(r, onStep) {
      const mine = run, live = () => mine === run, last = r.events.length - 1;
      for (let i = 0; i <= last; i++) {
        const e = r.events[i], at = index(e.component); if (!live()) return;
        if (at >= 0) { await go(at); if (!live()) return; mark(e.component, "working"); }
        onStep(i); await pause(at >= 0 ? 380 : 120); if (!live()) return;
        if (at >= 0) mark(e.component, "done");
      }
      if (r.waiting_on?.length) { mark("tollgate", "waiting"); stage.ripple(HUE.amber); return; }
      await this.finish(r);
    },
    /** What happens after the gate: written to the database, turned away, or simply answered. */
    async finish(r) {
      const mine = run, live = () => mine === run; mark("lazarus", "done"); orb.visible = true;
      if (r.status === "finding_filed" || r.status === "recorded") {
        liftTo = 1; tone = HUE.green; mark("tollgate", "done"); await pause(450); if (!live()) return;
        await go(6, 0.8); if (!live()) return; mark("pgmcp", "written"); orb.visible = false; stage.ripple(HUE.green);
      } else if (r.status === "finding_rejected") { liftTo = 0; tone = HUE.red; mark("tollgate", "stopped"); stage.ripple(HUE.red); }
      else if (r.status === "answered") { tone = HUE.ice; stage.ripple(HUE.ice); }
      else { tone = HUE.red; stage.ripple(HUE.red); }
    },
    /** A decision made on a request that this page did not replay. */
    decide(r) { run++; focus = null; if (spot !== 5) { STOPS.slice(0, 5).forEach(([k]) => mark(k, "done")); spot = 5; orb.position.copy(above(5)); } return this.finish(r); },
    fail() { run++; tone = HUE.red; mark("lazarus", "idle"); mark("mnemosyne", "stopped"); },
    show(key) { focus = key; host.classList.toggle("focused", !!key); },
  };
}
