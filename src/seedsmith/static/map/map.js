// Seedsmith map: seed parsing and the original-world map, drawn from cubiomes (MIT) in WebAssembly.
// The Dockerfile puts cubiomes.js and cubiomes.wasm next to this file.
"use strict";
(function (root) {
  const LONG_MIN = -(2n ** 63n), LONG_MAX = 2n ** 63n - 1n;

  // Minecraft's WorldOptions.parseSeed: trimmed text that is a whole number in the 64-bit range is the
  // seed; any other text uses Java's String.hashCode. Blank means no seed (null).
  // Java's trim strips characters up to U+0020. Java's Long.parseLong also takes non-ASCII digits;
  // this takes ASCII digits only (ponytail: no tester types Arabic-Indic digits into a seed box).
  function parseSeed(text) {
    const s = text.replace(/^[\u0000-\u0020]+|[\u0000-\u0020]+$/g, "");
    if (!s) return null;
    if (/^[+-]?[0-9]+$/.test(s)) {
      const n = BigInt(s);
      if (n >= LONG_MIN && n <= LONG_MAX) return n;
    }
    let h = 0;
    for (let i = 0; i < s.length; i++) h = (Math.imul(h, 31) + s.charCodeAt(i)) | 0;  // UTF-16 units, like Java
    return BigInt(h);
  }

  // Vanilla 1.21.1 placement (same numbers as seedsmith.spec.STRUCTURES; a test keeps them equal).
  // type is cubiomes' StructureType for its biome check.
  const STRUCTURES = {
  // addY: height where an "add" change's biome is read (ponytail: for monuments and ancient cities this is
  // one point, not the game's full check; villages use the exact plains-piece point from cubiomes).
    village: {type: 5, spacing: 34, separation: 8, salt: 10387312, triangular: false, color: "#8a4b14", label: "Village", addY: 316},
    ocean_monument: {type: 8, spacing: 32, separation: 5, salt: 10387313, triangular: true, color: "#11a39a", label: "Ocean monument", addY: 316},
    ancient_city: {type: 13, spacing: 24, separation: 8, salt: 20083232, triangular: false, color: "#3b1d5e", label: "Ancient city", addY: -27},
  };
  const ADDED = "#16a34a", REMOVED = "#dc2626";

  const N = 256, PX = 2;           // grid cells per side, canvas pixels per cell
  const SCALES = [4, 16, 64];      // blocks per cell: 1024, 4096 and 16384 blocks across
  const Y = 316;                   // biome height: near the top, like cubiomes' village check, so no cave biomes show

  class MapView {
    constructor(module, canvas, info) {
      this.m = module; this.canvas = canvas; this.info = info;
      this.ctx = canvas.getContext("2d");
      canvas.width = canvas.height = N * PX;
      this.cx = 0; this.cz = 0; this.zoom = 1; this.seed = null;
      this.show = {village: true, ocean_monument: true, ancient_city: true};
      this.grid = this.m._malloc(N * N * 4);
      this.starts = this.m._malloc(8 * 20000);
      this.image = null; this.drawn = [];
      this.changes = {}; this.mode = "original"; this.counts = {}; this.proof = {};
      this.listen();
    }

    get scale() { return SCALES[this.zoom]; }

    // map: the "map" object from POST /changes. Structures it leaves out keep their vanilla starts.
    setChanges(map) {
      this.changes = {}; this.proof = {};
      for (const [name, c] of Object.entries(map || {})) {
        if (!STRUCTURES[name]) continue;  // buried treasure is not drawn
        this.changes[name] = {op: c.op, placement: c.placement, radius: c.radius,
                              biomes: new Set((c.biomes || []).map(b => b.replace("minecraft:", "")))};
      }
      this.mode = Object.keys(this.changes).length ? "compare" : "original";
      this.draw();
    }

    setMode(mode) { this.mode = mode; this.draw(); }

    // verdict: the server check's verdict. Its points are the starts /locate found in each world.
    setProof(verdict) {
      this.proof = {};
      for (const c of (verdict && verdict.changes) || []) {
        const name = c.change && c.change.structure;
        if (!STRUCTURES[name] || !c.points) continue;
        const set = pts => new Set(pts.map(([x, z]) => `${x},${z}`));
        this.proof[name] = {vanilla: set(c.points.vanilla || []), changed: set(c.points.changed || [])};
      }
      this.draw();
    }

    setSeed(seed) {
      const s = BigInt.asUintN(64, seed);
      this.m._map_set_seed(Number(s & 0xffffffffn), Number(s >> 32n));
      this.seed = seed;
      this.draw();
    }

    // block x of the left edge, in cells
    origin() { return [Math.floor(this.cx / this.scale) - N / 2, Math.floor(this.cz / this.scale) - N / 2]; }

    draw() {
      if (this.seed === null) return;
      const t = performance.now(), s = this.scale, [x0, z0] = this.origin();
      this.m._map_biome_grid(s, x0, z0, N, N, Y, this.grid);
      const ids = this.m.HEAP32.subarray(this.grid >> 2, (this.grid >> 2) + N * N);
      this.ids = Int32Array.from(ids);
      const img = this.ctx.createImageData(N * PX, N * PX), colors = {};
      for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
        const id = this.ids[j * N + i];
        const c = colors[id] ?? (colors[id] = this.m._map_biome_color(id));
        for (let dy = 0; dy < PX; dy++) for (let dx = 0; dx < PX; dx++) {
          const o = ((j * PX + dy) * N * PX + i * PX + dx) * 4;
          img.data[o] = c >> 16; img.data[o + 1] = (c >> 8) & 255; img.data[o + 2] = c & 255; img.data[o + 3] = 255;
        }
      }
      this.ctx.putImageData(img, 0, 0);
      this.drawn = []; this.counts = {};
      for (const [name, st] of Object.entries(STRUCTURES)) if (this.show[name]) this.drawStarts(name, st, x0, z0);
      this.drawOrigin(x0, z0);
      this.image = this.ctx.getImageData(0, 0, N * PX, N * PX);
      this.ms = Math.round(performance.now() - t);
      this.status(`${N * s} blocks across, centre x ${Math.round(this.cx)}, z ${Math.round(this.cz)}. Drawn in ${this.ms} ms.`);
      if (this.onDraw) this.onDraw(this);
    }

    // starts in the view for a placement, kept when ok(x, z) says the biome allows them
    startsIn(p, x0, z0, ok) {
      const s = this.scale, c0 = Math.floor(x0 * s / 16), d0 = Math.floor(z0 * s / 16), span = N * s / 16;
      const n = this.m._map_starts(p.spacing, p.separation, p.salt, p.triangular ? 1 : 0,
                                   c0, d0, c0 + span - 1, d0 + span - 1, this.starts, 20000);
      const a = this.m.HEAP32, b = this.starts >> 2, out = new Map();
      for (let k = 0; k < n; k++) {
        const x = a[b + 2 * k] * 16, z = a[b + 2 * k + 1] * 16;
        const px = (x / s - x0) * PX, pz = (z / s - z0) * PX;
        if (px < 0 || pz < 0 || px >= N * PX || pz >= N * PX || !ok(x, z)) continue;
        out.set(`${x},${z}`, {x, z, px, pz});
      }
      return out;
    }

    // vanilla starts, and starts with the pack: the pack's placement, its biome list, or none
    vanillaAndUpdated(name, st, x0, z0) {
      const viable = (x, z) => this.m._map_viable(st.type, x, z) !== 0;
      const vanilla = this.startsIn(st, x0, z0, viable);
      const c = this.changes[name];
      if (!c) return [vanilla, vanilla];
      if (c.op === "remove") return [vanilla, new Map()];
      if (c.op === "add") {
        const name_ = id => this.m.UTF8ToString(this.m._map_biome_name(id));
        const added = name === "village"
          ? (x, z) => c.biomes.has(name_(this.m._map_village_plains_biome(x, z)))
          : (x, z) => c.biomes.has(name_(this.m._map_biome_at(x + 8, st.addY, z + 8)));
        return [vanilla, this.startsIn(st, x0, z0, (x, z) => viable(x, z) || added(x, z))];
      }
      const p = c.placement;  // respace or clear_radius
      const placement = {spacing: p.spacing, separation: p.separation, salt: p.salt, triangular: p.spread_type === "triangular"};
      return [vanilla, this.startsIn(placement, x0, z0, viable)];
    }

    drawStarts(name, st, x0, z0) {
      const [vanilla, updated] = this.vanillaAndUpdated(name, st, x0, z0);
      const count = {removed: 0, added: 0, kept: 0, confirmed: 0, server_only: 0};
      const proof = this.proof[name];
      const marks = [];
      if (this.mode === "original") for (const v of vanilla.values()) marks.push([v, "kept"]);
      else if (this.mode === "updated") for (const u of updated.values()) marks.push([u, "kept"]);
      else {
        for (const [k, v] of vanilla) marks.push([v, updated.has(k) ? "kept" : "removed"]);
        for (const [k, u] of updated) if (!vanilla.has(k)) marks.push([u, "added"]);
      }
      // which server world confirms a mark: vanilla for original and removed, the changed world otherwise
      const worlds = kind => this.mode === "original" || kind === "removed" ? ["vanilla"]
        : this.mode === "updated" || kind === "added" ? ["changed"] : ["vanilla", "changed"];
      for (const [d, kind] of marks) {
        count[kind]++;
        const key = `${d.x},${d.z}`;
        const confirmed = !!proof && worlds(kind).some(w => proof[w].has(key));
        if (confirmed) count.confirmed++;
        this.drawn.push({name, kind, confirmed, x: d.x, z: d.z, px: d.px, pz: d.pz});
        this.mark(d.px, d.pz, kind === "kept" ? st.color : kind === "added" ? ADDED : REMOVED, kind === "removed");
        if (confirmed) this.tick(d.px, d.pz);
      }
      // starts the server found that the map does not show: a map error, drawn as a hollow square
      if (proof) {
        const shown = new Set(marks.map(([d]) => `${d.x},${d.z}`));
        const want = this.mode === "original" ? ["vanilla"] : this.mode === "updated" ? ["changed"] : ["vanilla", "changed"];
        const [x0b, z0b] = [x0 * this.scale, z0 * this.scale], size = N * this.scale;
        for (const w of want) for (const key of proof[w]) {
          const [x, z] = key.split(",").map(Number);
          if (shown.has(key) || x < x0b || z < z0b || x >= x0b + size || z >= z0b + size) continue;
          count.server_only++;
          const px = (x / this.scale - x0) * PX, pz = (z / this.scale - z0) * PX;
          this.drawn.push({name, kind: "server only", confirmed: true, x, z, px, pz});
          this.ctx.lineWidth = 2; this.ctx.strokeStyle = "#000"; this.ctx.strokeRect(px - 6, pz - 6, 12, 12);
        }
      }
      this.counts[name] = count;
      const c = this.changes[name];
      if (c && c.radius && this.mode !== "original") {
        const px = (0 - x0) * PX, pz = (0 - z0) * PX;
        this.ctx.beginPath(); this.ctx.arc(px, pz, c.radius / this.scale * PX, 0, 2 * Math.PI);
        this.ctx.setLineDash([6, 4]); this.ctx.lineWidth = 2; this.ctx.strokeStyle = REMOVED; this.ctx.stroke(); this.ctx.setLineDash([]);
      }
    }

    // a check mark up and right of a start: the server check found this start
    tick(px, pz) {
      const ctx = this.ctx, x = px + 5, y = pz - 5;
      for (const [w, c] of [[4, "#fff"], [2, "#000"]]) {
        ctx.lineWidth = w; ctx.strokeStyle = c;
        ctx.beginPath(); ctx.moveTo(x - 3, y); ctx.lineTo(x, y + 3); ctx.lineTo(x + 6, y - 4); ctx.stroke();
      }
    }

    mark(px, pz, color, cross) {
      const ctx = this.ctx;
      if (cross) {  // removed starts: a red cross with a white edge
        for (const w of [5, 3]) {
          ctx.lineWidth = w; ctx.strokeStyle = w === 5 ? "#fff" : color;
          ctx.beginPath(); ctx.moveTo(px - 5, pz - 5); ctx.lineTo(px + 5, pz + 5); ctx.moveTo(px + 5, pz - 5); ctx.lineTo(px - 5, pz + 5); ctx.stroke();
        }
        return;
      }
      ctx.beginPath(); ctx.arc(px, pz, 5, 0, 2 * Math.PI);
      ctx.fillStyle = color; ctx.fill();  // kept and added starts
      ctx.lineWidth = 2; ctx.strokeStyle = "#fff"; ctx.stroke();
    }

    drawOrigin(x0, z0) {
      const px = (0 / this.scale - x0) * PX, pz = (0 / this.scale - z0) * PX;
      this.ctx.strokeStyle = "#000"; this.ctx.lineWidth = 2;
      this.ctx.beginPath(); this.ctx.moveTo(px - 7, pz); this.ctx.lineTo(px + 7, pz);
      this.ctx.moveTo(px, pz - 7); this.ctx.lineTo(px, pz + 7); this.ctx.stroke();
    }

    zoomBy(step) {
      const z = Math.min(SCALES.length - 1, Math.max(0, this.zoom + step));
      if (z !== this.zoom) { this.zoom = z; this.draw(); }
    }

    status(text) { this.info.textContent = text; }

    // what is under a canvas pixel: block position, biome, and a start within 6 px
    at(px, pz) {
      const [x0, z0] = this.origin(), i = Math.floor(px / PX), j = Math.floor(pz / PX);
      const x = (x0 + px / PX) * this.scale, z = (z0 + pz / PX) * this.scale;
      const id = this.ids && i >= 0 && j >= 0 && i < N && j < N ? this.ids[j * N + i] : -1;
      const near = this.drawn.find(d => Math.hypot(d.px - px, d.pz - pz) <= 6);
      return {x: Math.round(x), z: Math.round(z), biome: id >= 0 ? this.m.UTF8ToString(this.m._map_biome_name(id)) : "", start: near};
    }

    listen() {
      const c = this.canvas;
      let drag = null;
      const pos = e => { const r = c.getBoundingClientRect(); return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height]; };
      c.addEventListener("pointerdown", e => { drag = {p: pos(e), moved: false}; c.setPointerCapture(e.pointerId); });
      c.addEventListener("pointermove", e => {
        const [px, pz] = pos(e);
        if (drag) {
          const dx = px - drag.p[0], dz = pz - drag.p[1];
          drag.moved = drag.moved || Math.abs(dx) + Math.abs(dz) > 2;
          if (this.image) { this.ctx.fillStyle = "#e5e7eb"; this.ctx.fillRect(0, 0, c.width, c.height); this.ctx.putImageData(this.image, dx, dz); }
          return;
        }
        const h = this.at(px, pz);
        const tag = !h.start ? "" : (h.start.kind === "server only" ? " (found by the server, missing on the map)"
          : (h.start.kind !== "kept" ? ` (${h.start.kind} by the pack)` : "") + (h.start.confirmed ? ", confirmed by the server check" : ""));
        const what = h.start ? `${STRUCTURES[h.start.name].label} at x ${h.start.x}, z ${h.start.z}${tag}` : `x ${h.x}, z ${h.z}: ${h.biome.replaceAll("_", " ")}`;
        c.title = what;
        this.status(what);
      });
      c.addEventListener("pointerup", e => {
        if (drag && drag.moved) {
          const [px, pz] = pos(e);
          this.cx -= (px - drag.p[0]) / PX * this.scale;
          this.cz -= (pz - drag.p[1]) / PX * this.scale;
          this.draw();
        }
        drag = null;
      });
      c.addEventListener("wheel", e => { e.preventDefault(); this.zoomBy(e.deltaY > 0 ? 1 : -1); }, {passive: false});
    }
  }

  const api = {parseSeed, STRUCTURES, MapView, SCALES};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SeedsmithMap = api;
})(typeof window !== "undefined" ? window : globalThis);
