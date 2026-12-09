/**
 * Laya Interactive Global Places Cartographic Map
 * Dark Nature Luxury interactive pan/zoom slippy-tile + vector route map:
 *   - Web Mercator CartoDB Dark Matter base tiles with automatic dark graticule fallback
 *   - Glowing Emerald (#36A982) markers + Gold (#C6A66B) active & curated route pins
 *   - Animated route polyline with Haversine segment distances
 *   - Clickable marker selection card + zoom/recenter controls
 */
(function () {
  const TILE_SIZE = 256;
  const instances = new WeakMap();

  function lonToTileX(lon, zoom) {
    return ((lon + 180) / 360) * Math.pow(2, zoom);
  }

  function latToTileY(lat, zoom) {
    const rad = (Math.max(-85, Math.min(85, lat)) * Math.PI) / 180;
    return (
      ((1 - Math.log(Math.tan(rad) + 1 / Math.cos(rad)) / Math.PI) / 2) *
      Math.pow(2, zoom)
    );
  }

  function haversineKm(lat1, lon1, lat2, lon2) {
    const r = 6371;
    const dlat = ((lat2 - lat1) * Math.PI) / 180;
    const dlon = ((lon2 - lon1) * Math.PI) / 180;
    const a =
      Math.sin(dlat / 2) ** 2 +
      Math.cos((lat1 * Math.PI) / 180) *
        Math.cos((lat2 * Math.PI) / 180) *
        Math.sin(dlon / 2) ** 2;
    return 2 * r * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
  }

  function tileToLon(tx, zoom) {
    return (tx / Math.pow(2, zoom)) * 360 - 180;
  }

  function tileToLat(ty, zoom) {
    const n = Math.PI - (2 * Math.PI * ty) / Math.pow(2, zoom);
    return (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
  }

  function destroy(container) {
    const prev = instances.get(container);
    if (prev && prev.rafId) window.cancelAnimationFrame(prev.rafId);
    instances.delete(container);
  }

  function render(container, options = {}) {
    if (!container) return;
    destroy(container);

    const places = (options.places || []).filter(
      (p) => p && p.latitude != null && p.longitude != null
    );
    const route = (options.route || []).filter(
      (r) => r && r.latitude != null && r.longitude != null
    );
    const center = options.center || (places[0] ? { latitude: places[0].latitude, longitude: places[0].longitude } : { latitude: 26.9124, longitude: 75.7873 });

    container.innerHTML = `
      <div class="dmap-toolbar">
        <div class="dmap-stats">
          <span>${places.length} mapped location(s)</span>
          ${route.length >= 2 ? `<span class="dmap-route-pill">Route Optimized · ${route.length} stops</span>` : ""}
        </div>
        <div class="dmap-controls">
          <button id="dmap-search-area" class="btn-orange-sm" type="button" hidden>↻ Search This Area</button>
          <button id="dmap-zoom-in" class="btn-outline-sm" type="button" aria-label="Zoom in map">+</button>
          <button id="dmap-zoom-out" class="btn-outline-sm" type="button" aria-label="Zoom out map">−</button>
          <button id="dmap-reset" class="btn-outline-sm" type="button">Fit All</button>
        </div>
      </div>
      <div class="dmap-stage">
        <canvas id="dmap-canvas" class="dmap-canvas" width="900" height="440"></canvas>
        <div id="dmap-popup" class="dmap-popup" hidden></div>
      </div>
      <p class="dmap-attribution">Map tiles © CARTO / © OpenStreetMap contributors · Drag to pan, scroll to zoom, click clusters to expand or any pin for details</p>
    `;

    const canvas = container.querySelector("#dmap-canvas");
    const popup = container.querySelector("#dmap-popup");
    const searchAreaBtn = container.querySelector("#dmap-search-area");
    const ctx = canvas.getContext("2d");

    const fitBoundsZoom = () => {
      if (places.length < 2) return 12.5;
      const lats = places.map((p) => Number(p.latitude));
      const lons = places.map((p) => Number(p.longitude));
      const span = Math.max(
        Math.max(...lats) - Math.min(...lats),
        Math.max(...lons) - Math.min(...lons),
        0.015
      );
      if (span > 4.0) return 6.5;
      if (span > 2.2) return 8;
      if (span > 0.8) return 10;
      if (span > 0.3) return 11;
      if (span > 0.12) return 12;
      if (span > 0.04) return 13;
      return 14;
    };

    const state = {
      centerLat: Number(center.latitude),
      centerLon: Number(center.longitude),
      zoom: fitBoundsZoom(),
      selectedId: places[0]?.place_id || null,
      dragging: false,
      lastX: 0,
      lastY: 0,
      tileCache: new Map(),
      screenMarkers: [],
      clusters: [],
      rafId: 0,
    };

    function getViewportBounds() {
      const w = canvas.clientWidth || 800;
      const h = canvas.clientHeight || 440;
      const cx = lonToTileX(state.centerLon, state.zoom);
      const cy = latToTileY(state.centerLat, state.zoom);
      const halfTilesX = w / (2 * TILE_SIZE);
      const halfTilesY = h / (2 * TILE_SIZE);
      const west = Math.max(-180, tileToLon(cx - halfTilesX, state.zoom));
      const east = Math.min(180, tileToLon(cx + halfTilesX, state.zoom));
      const north = Math.min(85, tileToLat(cy - halfTilesY, state.zoom));
      const south = Math.max(-85, tileToLat(cy + halfTilesY, state.zoom));
      return {
        lat: state.centerLat,
        lon: state.centerLon,
        bbox: [south, west, north, east],
      };
    }

    function markAreaMoved() {
      if (searchAreaBtn && typeof options.onSearchArea === "function") {
        searchAreaBtn.hidden = false;
      }
    }

    function resizeCanvas() {
      const w = Math.max(300, canvas.parentElement?.clientWidth || 800);
      const h = window.innerWidth < 640 ? 340 : 440;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return { w, h };
    }

    function project(lat, lon, w, h) {
      const cx = lonToTileX(state.centerLon, state.zoom);
      const cy = latToTileY(state.centerLat, state.zoom);
      const px = lonToTileX(lat ? lon : lon, state.zoom);
      const py = latToTileY(lat, state.zoom);
      return {
        x: w / 2 + (px - cx) * TILE_SIZE,
        y: h / 2 + (py - cy) * TILE_SIZE,
      };
    }

    function showPopup(place) {
      if (!popup || !place) return;
      popup.hidden = false;
      const coords = `${Number(place.latitude).toFixed(4)}° N, ${Number(place.longitude).toFixed(4)}° E`;
      popup.innerHTML = `
        <div class="dmap-popup-head">
          <span class="slot-pill">${String(place.category || "attraction").replace(/_/g, " ").toUpperCase()}</span>
          <button id="dmap-popup-close" class="btn-outline-sm" type="button" aria-label="Close popup">✕</button>
        </div>
        ${place.image_url ? `<img class="dmap-popup-img" src="${place.image_url}" alt="${place.name}" loading="lazy" />` : ""}
        <h4>${place.name}</h4>
        <p class="muted-dark">${place.address || place.location || coords}</p>
        ${place.description ? `<p class="dmap-popup-desc">${place.description}</p>` : ""}
        <div class="dmap-popup-meta">
          ${place.distance_km != null ? `<span>📍 ${place.distance_km} km</span>` : ""}
          ${place.estimated_duration ? `<span>⏱ ${place.estimated_duration}</span>` : ""}
          ${place.opening_hours ? `<span>🕒 ${place.opening_hours}</span>` : ""}
          ${place.entry_fee ? `<span>🎟 ${place.entry_fee}</span>` : ""}
          ${place.accessibility ? `<span>♿ ${place.accessibility}</span>` : ""}
        </div>
        <div class="guide-stop-links">
          ${place.map_url ? `<a class="btn-outline-sm" href="${place.map_url}" target="_blank" rel="noopener">Maps ↗</a>` : ""}
          ${place.website ? `<a class="btn-outline-sm" href="${place.website}" target="_blank" rel="noopener">Website ↗</a>` : ""}
          ${place.wikipedia_url ? `<a class="btn-outline-sm" href="${place.wikipedia_url}" target="_blank" rel="noopener">Wikipedia</a>` : ""}
          <button class="btn-orange-sm js-dmap-plan" type="button" data-place="${place.name}, ${place.location || ""}">Plan Here →</button>
        </div>
      `;
      popup.querySelector("#dmap-popup-close")?.addEventListener("click", () => {
        popup.hidden = true;
      });
      popup.querySelector(".js-dmap-plan")?.addEventListener("click", (e) => {
        if (typeof options.onPlanHere === "function") {
          options.onPlanHere(e.currentTarget.dataset.place || place.name);
        }
      });
    }

    function loadTile(z, x, y) {
      const key = `${z}/${x}/${y}`;
      if (state.tileCache.has(key)) return state.tileCache.get(key);
      const entry = { img: new Image(), loaded: false, failed: false };
      entry.img.crossOrigin = "anonymous";
      entry.img.onload = () => {
        entry.loaded = true;
        draw();
      };
      entry.img.onerror = () => {
        entry.failed = true;
      };
      entry.img.src = `https://a.basemaps.cartocdn.com/dark_all/${z}/${x}/${y}.png`;
      state.tileCache.set(key, entry);
      return entry;
    }

    function draw() {
      const { w, h } = resizeCanvas();
      ctx.fillStyle = "#101C18";
      ctx.fillRect(0, 0, w, h);

      // Subtle architectural coordinate grid (visible immediately & when offline)
      ctx.strokeStyle = "rgba(54, 169, 130, 0.10)";
      ctx.lineWidth = 1;
      for (let gx = 0; gx < w; gx += 48) {
        ctx.beginPath();
        ctx.moveTo(gx, 0);
        ctx.lineTo(gx, h);
        ctx.stroke();
      }
      for (let gy = 0; gy < h; gy += 48) {
        ctx.beginPath();
        ctx.moveTo(0, gy);
        ctx.lineTo(w, gy);
        ctx.stroke();
      }

      // Slippy dark tiles
      const maxTile = Math.pow(2, Math.floor(state.zoom));
      const zInt = Math.floor(state.zoom);
      const scaleFactor = Math.pow(2, state.zoom - zInt);
      const cxTile = lonToTileX(state.centerLon, zInt);
      const cyTile = latToTileY(state.centerLat, zInt);
      const scaledTile = TILE_SIZE * scaleFactor;
      const halfX = Math.ceil(w / (2 * scaledTile)) + 1;
      const halfY = Math.ceil(h / (2 * scaledTile)) + 1;
      const baseTx = Math.floor(cxTile);
      const baseTy = Math.floor(cyTile);

      for (let dx = -halfX; dx <= halfX; dx += 1) {
        for (let dy = -halfY; dy <= halfY; dy += 1) {
          const tx = ((baseTx + dx) % maxTile + maxTile) % maxTile;
          const ty = baseTy + dy;
          if (ty < 0 || ty >= maxTile) continue;
          const tile = loadTile(zInt, tx, ty);
          if (tile.loaded) {
            const screenX = w / 2 + (baseTx + dx - cxTile) * scaledTile;
            const screenY = h / 2 + (ty - cyTile) * scaledTile;
            ctx.globalAlpha = 0.85;
            ctx.drawImage(tile.img, screenX, screenY, scaledTile + 0.5, scaledTile + 0.5);
            ctx.globalAlpha = 1;
          }
        }
      }

      // Draw optimized route polyline & distance segments
      if (route.length >= 2) {
        ctx.save();
        ctx.strokeStyle = "#C6A66B";
        ctx.lineWidth = 2.5;
        ctx.setLineDash([7, 5]);
        ctx.beginPath();
        route.forEach((pt, idx) => {
          const pos = project(Number(pt.latitude), Number(pt.longitude), w, h);
          if (idx === 0) ctx.moveTo(pos.x, pos.y);
          else ctx.lineTo(pos.x, pos.y);
        });
        ctx.stroke();
        ctx.restore();

        for (let i = 0; i < route.length - 1; i += 1) {
          const a = project(Number(route[i].latitude), Number(route[i].longitude), w, h);
          const b = project(Number(route[i + 1].latitude), Number(route[i + 1].longitude), w, h);
          const dist = haversineKm(
            Number(route[i].latitude),
            Number(route[i].longitude),
            Number(route[i + 1].latitude),
            Number(route[i + 1].longitude)
          );
          const mx = (a.x + b.x) / 2;
          const my = (a.y + b.y) / 2;
          ctx.fillStyle = "rgba(16, 28, 24, 0.86)";
          ctx.fillRect(mx - 22, my - 9, 44, 18);
          ctx.fillStyle = "#DEC088";
          ctx.font = "600 10px Inter, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(`${dist.toFixed(1)} km`, mx, my);
        }
      }

      // Center anchor crosshair
      const cPos = project(Number(center.latitude), Number(center.longitude), w, h);
      ctx.strokeStyle = "rgba(198, 166, 107, 0.75)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(cPos.x, cPos.y, 8, 0, Math.PI * 2);
      ctx.stroke();

      // Attraction markers with screen-space clustering when zoomed out
      state.screenMarkers = [];
      state.clusters = [];
      const projected = places.map((p, idx) => ({
        place: p,
        idx,
        pos: project(Number(p.latitude), Number(p.longitude), w, h),
      }));

      const clusterDistPx = state.zoom < 14.5 ? 28 : 0;
      const visited = new Set();
      const clusters = [];
      projected.forEach((item, i) => {
        if (visited.has(i)) return;
        visited.add(i);
        const group = [item];
        if (clusterDistPx > 0 && item.place.place_id !== state.selectedId) {
          projected.forEach((other, j) => {
            if (visited.has(j) || other.place.place_id === state.selectedId) return;
            if (Math.hypot(item.pos.x - other.pos.x, item.pos.y - other.pos.y) <= clusterDistPx) {
              visited.add(j);
              group.push(other);
            }
          });
        }
        clusters.push(group);
      });

      clusters.forEach((group) => {
        if (group.length === 1) {
          const { place: p, idx, pos } = group[0];
          const isSelected = p.place_id === state.selectedId;
          const routeIdx = route.findIndex((r) => r.place_id === p.place_id);
          const isGem = Boolean(p.is_hidden_gem);
          const radius = isSelected ? 10 : 7;

          ctx.beginPath();
          ctx.arc(pos.x, pos.y, radius + 5, 0, Math.PI * 2);
          ctx.fillStyle = isSelected || isGem || routeIdx >= 0
            ? "rgba(198, 166, 107, 0.25)"
            : "rgba(54, 169, 130, 0.24)";
          ctx.fill();

          ctx.beginPath();
          ctx.arc(pos.x, pos.y, radius, 0, Math.PI * 2);
          ctx.fillStyle = isSelected || isGem || routeIdx >= 0 ? "#C6A66B" : "#36A982";
          ctx.fill();
          ctx.lineWidth = 2;
          ctx.strokeStyle = "#101C18";
          ctx.stroke();

          ctx.fillStyle = "#101C18";
          ctx.font = "700 9px Inter, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          const tagText = routeIdx >= 0 ? String(routeIdx + 1) : String(idx + 1);
          ctx.fillText(tagText, pos.x, pos.y + 0.5);

          if (isSelected || idx < 6 || routeIdx >= 0) {
            const shortLabel = p.name.length > 22 ? `${p.name.slice(0, 21)}…` : p.name;
            ctx.font = "600 11px Inter, sans-serif";
            const tw = ctx.measureText(shortLabel).width + 10;
            ctx.fillStyle = "rgba(16, 28, 24, 0.86)";
            ctx.fillRect(pos.x - tw / 2, pos.y - radius - 22, tw, 16);
            ctx.fillStyle = isSelected ? "#DEC088" : "#F1F0E8";
            ctx.fillText(shortLabel, pos.x, pos.y - radius - 14);
          }

          state.screenMarkers.push({ place: p, x: pos.x, y: pos.y, r: radius + 6 });
        } else {
          // Cluster circle
          const avgX = group.reduce((s, g) => s + g.pos.x, 0) / group.length;
          const avgY = group.reduce((s, g) => s + g.pos.y, 0) / group.length;
          const avgLat = group.reduce((s, g) => s + Number(g.place.latitude), 0) / group.length;
          const avgLon = group.reduce((s, g) => s + Number(g.place.longitude), 0) / group.length;
          const cr = 14 + Math.min(8, group.length);

          ctx.beginPath();
          ctx.arc(avgX, avgY, cr + 5, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(54, 169, 130, 0.25)";
          ctx.fill();

          ctx.beginPath();
          ctx.arc(avgX, avgY, cr, 0, Math.PI * 2);
          ctx.fillStyle = "#20382F";
          ctx.fill();
          ctx.lineWidth = 2;
          ctx.strokeStyle = "#36A982";
          ctx.stroke();

          ctx.fillStyle = "#F1F0E8";
          ctx.font = "700 11px Inter, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(String(group.length), avgX, avgY);

          state.clusters.push({ x: avgX, y: avgY, r: cr + 4, lat: avgLat, lon: avgLon });
        }
      });
    }

    canvas.addEventListener("pointerdown", (ev) => {
      state.dragging = true;
      state.moved = false;
      state.lastX = ev.clientX;
      state.lastY = ev.clientY;
    });
    window.addEventListener("pointerup", () => {
      state.dragging = false;
    });
    canvas.addEventListener("pointermove", (ev) => {
      if (!state.dragging) return;
      const dx = ev.clientX - state.lastX;
      const dy = ev.clientY - state.lastY;
      if (Math.abs(dx) + Math.abs(dy) > 3) {
        state.moved = true;
        markAreaMoved();
      }
      state.lastX = ev.clientX;
      state.lastY = ev.clientY;
      const scale = 360 / (TILE_SIZE * Math.pow(2, state.zoom));
      state.centerLon -= dx * scale;
      state.centerLat = Math.max(-80, Math.min(80, state.centerLat + dy * scale * Math.cos((state.centerLat * Math.PI) / 180)));
      draw();
    });
    canvas.addEventListener("click", (ev) => {
      if (state.moved) return;
      const rect = canvas.getBoundingClientRect();
      const x = ev.clientX - rect.left;
      const y = ev.clientY - rect.top;
      const hitCluster = state.clusters.find((c) => Math.hypot(c.x - x, c.y - y) <= c.r);
      if (hitCluster) {
        state.centerLat = hitCluster.lat;
        state.centerLon = hitCluster.lon;
        state.zoom = Math.min(16, state.zoom + 1.8);
        markAreaMoved();
        draw();
        return;
      }
      const hit = state.screenMarkers.find((m) => Math.hypot(m.x - x, m.y - y) <= m.r);
      if (hit) {
        state.selectedId = hit.place.place_id;
        showPopup(hit.place);
        draw();
      }
    });
    canvas.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        const delta = ev.deltaY < 0 ? 0.6 : -0.6;
        state.zoom = Math.max(3, Math.min(16.5, state.zoom + delta));
        markAreaMoved();
        draw();
      },
      { passive: false }
    );

    searchAreaBtn?.addEventListener("click", () => {
      if (typeof options.onSearchArea === "function") {
        searchAreaBtn.hidden = true;
        options.onSearchArea(getViewportBounds());
      }
    });

    container.querySelector("#dmap-zoom-in")?.addEventListener("click", () => {
      state.zoom = Math.min(16.5, state.zoom + 0.8);
      markAreaMoved();
      draw();
    });
    container.querySelector("#dmap-zoom-out")?.addEventListener("click", () => {
      state.zoom = Math.max(3, state.zoom - 0.8);
      markAreaMoved();
      draw();
    });
    container.querySelector("#dmap-reset")?.addEventListener("click", () => {
      state.centerLat = Number(center.latitude);
      state.centerLon = Number(center.longitude);
      state.zoom = fitBoundsZoom();
      draw();
    });

    if (places[0]) showPopup(places[0]);
    draw();
    instances.set(container, state);

    return {
      focusPlace: (placeId) => {
        const target = places.find((p) => p.place_id === placeId);
        if (!target) return;
        state.selectedId = target.place_id;
        state.centerLat = Number(target.latitude);
        state.centerLon = Number(target.longitude);
        if (state.zoom < 13) state.zoom = 13.5;
        showPopup(target);
        draw();
      },
    };
  }

  window.LayaDiscoveryMap = { render, destroy };
})();
