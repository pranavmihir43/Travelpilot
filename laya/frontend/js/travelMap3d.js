/**
 * LAYA — INTELLIGENT TRAVEL COMMAND CENTER
 * Replaces generic decorative wireframe globe with a real geospatial interface:
 *   - MapLibre GL JS + CARTO Dark Matter raster tiles (automatic Web Mercator Canvas fallback)
 *   - Distinct category markers: Hotels, Restaurants, Attractions, Transport Hubs, Hidden Gems
 *   - Real backend GeoJSON routes (Intercity Origin→Hub→Destination corridor + Daily Sightseeing Loop)
 *   - Interactive Daily Timeline highlighting per-day routes, attractions, dining, transit times & spend
 *   - Side-by-side AI Travel Intelligence Panel powered strictly by verified backend trip payloads
 */
(function () {
  const CARTO_DARK_TILES = [
    "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
    "https://b.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
    "https://c.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png",
  ];

  const CATEGORY_META = {
    hotel: { label: "Hotel", color: "#C6A66B", bg: "#2B2416", icon: "H" },
    restaurant: { label: "Dining", color: "#E2955A", bg: "#2E1F14", icon: "R" },
    place: { label: "Attraction", color: "#36A982", bg: "#122B22", icon: "A" },
    attraction: { label: "Attraction", color: "#36A982", bg: "#122B22", icon: "A" },
    activity: { label: "Activity", color: "#58C79F", bg: "#132E24", icon: "✦" },
    transport: { label: "Transport Hub", color: "#DCEBFA", bg: "#192A38", icon: "T" },
    gem: { label: "Hidden Gem", color: "#E5C17B", bg: "#2B2415", icon: "◆" },
  };

  const SHOWCASE_CORRIDORS = [
    {
      title: "Sikkim & Kanchenjunga",
      country: "India",
      originName: "Bengaluru",
      originCoords: [77.5946, 12.9716],
      hubName: "Bagdogra Airport (IXB)",
      hubCoords: [88.3286, 26.6812],
      latitude: 27.3389,
      longitude: 88.6065,
      mode: "Flight + Mountain Cab",
      distanceKm: 2040,
      durationLabel: "~3h flight + 4.5h ridge transfer",
      image_url: "/static/assets/hero-travel.jpg",
      description: "High Himalayan passes via Bagdogra gateway: Tsomgo Lake, Rumtek Monastery, and MG Marg.",
      plan_query: "Sikkim, India — alpine lakes, monasteries, and mountain viewpoints",
    },
    {
      title: "Jaipur Royal Citadel",
      country: "Rajasthan, India",
      originName: "Bengaluru",
      originCoords: [77.5946, 12.9716],
      hubName: "Jaipur International Airport (JAI)",
      hubCoords: [75.8122, 26.8242],
      latitude: 26.9124,
      longitude: 75.7873,
      mode: "Flight / Direct Rail",
      distanceKm: 1930,
      durationLabel: "~2h 40m flight",
      image_url: "/static/assets/dest-jaipur.jpg",
      description: "Hawa Mahal, Amber Fort ramparts, City Palace courtyards, and heritage stepwells.",
      plan_query: "Jaipur, India — royal forts, palaces, and local markets",
    },
    {
      title: "Goa Coastline",
      country: "India",
      originName: "Bengaluru",
      originCoords: [77.5946, 12.9716],
      hubName: "Manohar Intl Airport (GOX)",
      hubCoords: [73.8617, 15.7291],
      latitude: 15.4909,
      longitude: 73.8278,
      mode: "Overnight Train / Bus / Flight",
      distanceKm: 560,
      durationLabel: "~1h 15m flight or ~11h sleeper",
      image_url: "/static/assets/dest-goa.jpg",
      description: "Arabian Sea coves, Chapora Fort cliffs, Old Goa basilicas, and coastal spice kitchens.",
      plan_query: "Goa, India — quiet beaches, forts, and coastal seafood",
    },
    {
      title: "Munnar Tea Valleys",
      country: "Kerala, India",
      originName: "Bengaluru",
      originCoords: [77.5946, 12.9716],
      hubName: "Cochin Airport (COK)",
      hubCoords: [76.4019, 10.152],
      latitude: 10.0889,
      longitude: 77.0595,
      mode: "Rail / Highway Bus",
      distanceKm: 475,
      durationLabel: "~9h road corridor",
      image_url: "/static/assets/dest-munnar.jpg",
      description: "Western Ghats tea estates, Eravikulam ridge trails, and Top Station viewpoints.",
      plan_query: "Munnar, Kerala — misty tea hills, waterfalls, and nature trails",
    },
    {
      title: "Tokyo & Mount Fuji",
      country: "Japan",
      originName: "Bengaluru",
      originCoords: [77.5946, 12.9716],
      hubName: "Haneda Airport (HND)",
      hubCoords: [139.7798, 35.5494],
      latitude: 35.6762,
      longitude: 139.6503,
      mode: "International Flight",
      distanceKm: 6680,
      durationLabel: "~8h 30m flight",
      image_url: "/static/assets/dest-tokyo.jpg",
      description: "Shinjuku skylines, Senso-ji heritage lanes, Tsukiji outer market, and Fuji vistas.",
      plan_query: "Tokyo, Japan — vibrant districts, temples, and street food",
    },
  ];

  const instances = new WeakMap();

  function escapeHtml(val) {
    return String(val ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function haversineKm(lat1, lon1, lat2, lon2) {
    const r = 6371;
    const dLat = ((lat2 - lat1) * Math.PI) / 180;
    const dLon = ((lon2 - lon1) * Math.PI) / 180;
    const a =
      Math.sin(dLat / 2) ** 2 +
      Math.cos((lat1 * Math.PI) / 180) *
        Math.cos((lat2 * Math.PI) / 180) *
        Math.sin(dLon / 2) ** 2;
    return 2 * r * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
  }

  function normalizeCategory(itemType) {
    const raw = String(itemType || "place").toLowerCase().trim();
    if (raw === "hotel" || raw === "stay") return "hotel";
    if (raw === "restaurant" || raw === "dining" || raw === "cafe" || raw === "food") return "restaurant";
    if (raw === "transport" || raw === "station" || raw === "airport" || raw === "flight" || raw === "train" || raw === "bus") return "transport";
    if (raw === "gem" || raw === "hidden_gem") return "gem";
    if (raw === "activity") return "activity";
    return "place";
  }

  function formatMoneyShort(amount, curr = "INR") {
    const n = Number(amount || 0);
    if (!Number.isFinite(n) || n <= 0) return null;
    const sym = curr === "INR" ? "₹" : curr === "USD" ? "$" : curr === "EUR" ? "€" : curr === "GBP" ? "£" : `${curr} `;
    return `${sym}${Math.round(n).toLocaleString("en-IN")}`;
  }

  function buildSmoothArcCoords(coordsList) {
    if (!coordsList || coordsList.length < 2) return coordsList || [];
    const out = [];
    for (let i = 0; i < coordsList.length - 1; i += 1) {
      const [lon1, lat1] = coordsList[i];
      const [lon2, lat2] = coordsList[i + 1];
      const dist = haversineKm(lat1, lon1, lat2, lon2);
      const steps = dist > 200 ? 28 : 8;
      const arcLift = dist > 300 ? Math.min(4.5, dist * 0.0012) : 0;
      for (let s = 0; s < steps; s += 1) {
        const t = s / steps;
        const lng = lon1 + (lon2 - lon1) * t;
        const lat = lat1 + (lat2 - lat1) * t + Math.sin(t * Math.PI) * arcLift;
        out.push([lng, lat]);
      }
    }
    out.push(coordsList[coordsList.length - 1]);
    return out;
  }

  function destroyContainer(container) {
    const prev = instances.get(container);
    if (!prev) return;
    if (prev.map && typeof prev.map.remove === "function") {
      try {
        prev.map.remove();
      } catch (_e) {
        // Ignore cleanup errors
      }
    }
    if (prev.markers) {
      prev.markers.forEach((m) => {
        try {
          m.remove();
        } catch (_e) {
          // Ignore
        }
      });
    }
    instances.delete(container);
  }

  function makeDarkRasterStyle(routesGeoJson, dayRouteGeoJson) {
    return {
      version: 8,
      sources: {
        "carto-dark": {
          type: "raster",
          tiles: CARTO_DARK_TILES,
          tileSize: 256,
          attribution: "© OpenStreetMap contributors © CARTO",
        },
        "intercity-route": {
          type: "geojson",
          data: routesGeoJson || { type: "FeatureCollection", features: [] },
        },
        "day-route": {
          type: "geojson",
          data: dayRouteGeoJson || { type: "FeatureCollection", features: [] },
        },
      },
      layers: [
        {
          id: "bg-forest",
          type: "background",
          paint: { "background-color": "#101c18" },
        },
        {
          id: "carto-dark-layer",
          type: "raster",
          source: "carto-dark",
          paint: {
            "raster-opacity": 0.92,
            "raster-saturation": -0.35,
            "raster-contrast": 0.08,
          },
        },
        {
          id: "intercity-route-casing",
          type: "line",
          source: "intercity-route",
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": "#0b1512",
            "line-width": 6,
            "line-opacity": 0.7,
          },
        },
        {
          id: "intercity-route-line",
          type: "line",
          source: "intercity-route",
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": "#36a982",
            "line-width": 3,
            "line-dasharray": [2, 1.4],
            "line-opacity": 0.95,
          },
        },
        {
          id: "day-route-casing",
          type: "line",
          source: "day-route",
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": "#101c18",
            "line-width": 6.5,
            "line-opacity": 0.85,
          },
        },
        {
          id: "day-route-line",
          type: "line",
          source: "day-route",
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": "#c6a66b",
            "line-width": 3.5,
            "line-opacity": 0.98,
          },
        },
      ],
    };
  }

  function renderFallbackCanvasMap(host, points, intercityCoords, dayCoords, onSelectPoint) {
    if (!host) return null;
    host.innerHTML = `<canvas class="cmd-fallback-canvas" width="880" height="440"></canvas>`;
    const canvas = host.querySelector("canvas");
    const ctx = canvas.getContext("2d");
    const width = (canvas.width = Math.max(320, host.clientWidth || 760));
    const height = (canvas.height = Math.max(300, host.clientHeight || 420));

    const allCoords = [
      ...points.map((p) => [Number(p.longitude), Number(p.latitude)]),
      ...(intercityCoords || []),
      ...(dayCoords || []),
    ].filter((c) => Number.isFinite(c[0]) && Number.isFinite(c[1]));

    if (!allCoords.length) return null;
    const lons = allCoords.map((c) => c[0]);
    const lats = allCoords.map((c) => c[1]);
    const minLon = Math.min(...lons);
    const maxLon = Math.max(...lons);
    const minLat = Math.min(...lats);
    const maxLat = Math.max(...lats);
    const spanLon = Math.max(0.05, maxLon - minLon);
    const spanLat = Math.max(0.05, maxLat - minLat);
    const pad = 48;

    const project = (lon, lat) => [
      pad + ((lon - minLon) / spanLon) * (width - pad * 2),
      height - pad - ((lat - minLat) / spanLat) * (height - pad * 2),
    ];

    ctx.fillStyle = "#101c18";
    ctx.fillRect(0, 0, width, height);
    ctx.strokeStyle = "rgba(54, 169, 130, 0.12)";
    ctx.lineWidth = 1;
    for (let x = 0; x < width; x += 48) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, height);
      ctx.stroke();
    }
    for (let y = 0; y < height; y += 48) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
      ctx.stroke();
    }

    const drawPath = (coords, color, dashed) => {
      if (!coords || coords.length < 2) return;
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.6;
      if (dashed) ctx.setLineDash([7, 5]);
      ctx.beginPath();
      coords.forEach(([lon, lat], i) => {
        const [x, y] = project(lon, lat);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.restore();
    };

    drawPath(intercityCoords, "#36a982", true);
    drawPath(dayCoords, "#c6a66b", false);

    const screenPts = [];
    points.forEach((p, idx) => {
      const cat = normalizeCategory(p.item_type);
      const meta = CATEGORY_META[cat] || CATEGORY_META.place;
      const [x, y] = project(Number(p.longitude), Number(p.latitude));
      ctx.fillStyle = meta.bg;
      ctx.strokeStyle = meta.color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(x, y, 8, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#f1f0e8";
      ctx.font = "600 10px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(p.order || idx + 1), x, y);
      screenPts.push({ x, y, point: p });
    });

    canvas.addEventListener("click", (ev) => {
      const rect = canvas.getBoundingClientRect();
      const cx = ((ev.clientX - rect.left) / rect.width) * width;
      const cy = ((ev.clientY - rect.top) / rect.height) * height;
      const hit = screenPts.find((sp) => Math.hypot(sp.x - cx, sp.y - cy) <= 14);
      if (hit && typeof onSelectPoint === "function") onSelectPoint(hit.point);
    });

    return {
      isFallback: true,
      flyToPoint: () => {},
      fitBoundsCoords: () => {},
      togglePitch: () => {},
    };
  }

  function buildMarkerElement(point, isDimmed, badgeNum) {
    const cat = normalizeCategory(point.item_type);
    const meta = CATEGORY_META[cat] || CATEGORY_META.place;
    const el = document.createElement("button");
    el.type = "button";
    el.className = `cmd-marker cmd-marker--${cat}${isDimmed ? " is-dimmed" : ""}`;
    el.style.setProperty("--marker-color", meta.color);
    el.style.setProperty("--marker-bg", meta.bg);
    el.setAttribute("aria-label", `${meta.label}: ${point.title || "Location"}`);
    el.title = `${point.title || "Stop"} (${meta.label})`;
    el.innerHTML = `<span class="cmd-marker-code">${escapeHtml(badgeNum != null ? String(badgeNum) : meta.icon)}</span>`;
    return el;
  }

  function popupHtmlForPoint(point, displayCurrency) {
    const cat = normalizeCategory(point.item_type);
    const meta = CATEGORY_META[cat] || CATEGORY_META.place;
    const coords = `${Number(point.latitude).toFixed(4)}° N, ${Number(point.longitude).toFixed(4)}° E`;
    const priceStr = point.estimated_cost ? formatMoneyShort(point.estimated_cost, point.cost_currency || displayCurrency || "INR") : null;
    const transit = point.transit_from_prev && point.transit_from_prev.distance_km
      ? `${point.transit_from_prev.distance_km} km · ~${point.transit_from_prev.estimated_minutes || 0} min (${point.transit_from_prev.mode})`
      : null;
    const mapsHref = `https://www.google.com/maps/search/?api=1&query=${point.latitude},${point.longitude}`;
    return `
      <div class="cmd-popup-card">
        <span class="cmd-popup-badge" style="color:${meta.color};">${escapeHtml(meta.label.toUpperCase())}${point.day_number ? ` · DAY ${point.day_number}` : ""}</span>
        <h4>${escapeHtml(point.title || "Location")}</h4>
        <p class="cmd-popup-meta">${escapeHtml(point.address || coords)}</p>
        ${point.schedule_window ? `<p class="cmd-popup-line">🕒 ${escapeHtml(point.schedule_window)}</p>` : ""}
        ${point.opening_hours ? `<p class="cmd-popup-line">🏛️ Hours: ${escapeHtml(point.opening_hours)}</p>` : ""}
        ${transit ? `<p class="cmd-popup-line">🧭 From previous: ${escapeHtml(transit)}</p>` : ""}
        ${priceStr ? `<p class="cmd-popup-line">💳 Est.: ${escapeHtml(priceStr)} (${escapeHtml(point.price_source || "estimated")})</p>` : ""}
        ${point.selection_reason ? `<p class="cmd-popup-reason">${escapeHtml(point.selection_reason)}</p>` : ""}
        <div class="cmd-popup-actions">
          <button class="btn-orange-sm js-map3d-gems-btn" type="button" data-lat="${point.latitude}" data-lon="${point.longitude}">Nearby Gems</button>
          <a class="btn-outline-sm" href="${mapsHref}" target="_blank" rel="noopener">Maps ↗</a>
          ${point.booking_url ? `<a class="btn-outline-sm" href="${escapeHtml(point.booking_url)}" target="_blank" rel="noopener">Supplier ↗</a>` : ""}
        </div>
      </div>
    `;
  }

  function renderSelectedInspector(container, point, displayCurrency) {
    const card = container.querySelector("#cmd-selected-card");
    if (!card || !point) return;
    card.hidden = false;
    const cat = normalizeCategory(point.item_type);
    const meta = CATEGORY_META[cat] || CATEGORY_META.place;
    const coords = `${Number(point.latitude).toFixed(3)}° N, ${Number(point.longitude).toFixed(3)}° E`;
    const mapsHref = `https://www.google.com/maps/search/?api=1&query=${point.latitude},${point.longitude}`;
    const priceText = point.estimated_cost ? formatMoneyShort(point.estimated_cost, point.cost_currency || displayCurrency || "INR") : null;
    card.innerHTML = `
      <div class="cmd-selected-top">
        <span class="cmd-cat-tag" style="border-color:${meta.color};color:${meta.color};">${escapeHtml(meta.label)}${point.day_number ? ` · Day ${point.day_number}` : ""}</span>
        <span class="cmd-coords-tag">${escapeHtml(coords)}</span>
      </div>
      <h4>${escapeHtml(point.title || "Selected Point")}</h4>
      <p class="cmd-selected-desc">${escapeHtml(point.selection_reason || point.description || point.address || "Verified map location")}</p>
      <div class="cmd-selected-meta-row">
        ${point.schedule_window ? `<span>🕒 ${escapeHtml(point.schedule_window)}</span>` : ""}
        ${point.rating ? `<span>★ ${Number(point.rating).toFixed(1)}</span>` : ""}
        ${priceText ? `<span>${escapeHtml(priceText)} (${escapeHtml(point.price_source || "est.")})</span>` : ""}
      </div>
      <div class="guide-stop-links">
        <button class="btn-orange-sm js-map3d-gems-btn" type="button" data-lat="${point.latitude}" data-lon="${point.longitude}">Nearby Gems</button>
        <a class="btn-outline-sm" href="${mapsHref}" target="_blank" rel="noopener">Open Maps ↗</a>
        ${point.booking_url ? `<a class="btn-outline-sm" href="${escapeHtml(point.booking_url)}" target="_blank" rel="noopener">Booking Link ↗</a>` : ""}
      </div>
    `;
  }

  function buildRouteFeatures(points, activeDay, intercityPoints) {
    const intercityCoords = buildSmoothArcCoords(
      (intercityPoints || [])
        .filter((p) => p && p.latitude != null && p.longitude != null)
        .map((p) => [Number(p.longitude), Number(p.latitude)])
    );
    const intercityGeoJson = {
      type: "FeatureCollection",
      features: intercityCoords.length >= 2 ? [{ type: "Feature", geometry: { type: "LineString", coordinates: intercityCoords } }] : [],
    };

    const dayStops = (points || [])
      .filter((p) => p && p.latitude != null && p.longitude != null && normalizeCategory(p.item_type) !== "gem" && normalizeCategory(p.item_type) !== "transport")
      .filter((p) => (activeDay === "all" ? true : Number(p.day_number) === Number(activeDay)));

    const dayCoords = dayStops.map((p) => [Number(p.longitude), Number(p.latitude)]);
    const dayGeoJson = {
      type: "FeatureCollection",
      features: dayCoords.length >= 2 ? [{ type: "Feature", geometry: { type: "LineString", coordinates: dayCoords } }] : [],
    };
    return { intercityGeoJson, dayGeoJson, intercityCoords, dayCoords };
  }

  function buildDayTimelineDetailHtml(guide, selectedDay, displayCurrency) {
    const days = guide?.days_guide || [];
    const stats = guide?.command_center?.daily_stats || [];
    if (!days.length) {
      return `<div class="cmd-empty-note">Generate a full itinerary to unlock the day-by-day route timeline, travel durations, and daily expenditure.</div>`;
    }

    if (selectedDay === "all") {
      const cards = days
        .map((d) => {
          const st = stats.find((x) => Number(x.day_number) === Number(d.day_number)) || {};
          const attrCnt = st.attractions_count ?? (d.stops || []).filter((s) => ["place", "attraction", "gem"].includes(normalizeCategory(s.item_type))).length;
          const restCnt = st.restaurants_count ?? (d.stops || []).filter((s) => normalizeCategory(s.item_type) === "restaurant").length;
          const spend = st.estimated_spend ?? (d.stops || []).reduce((acc, s) => acc + Number(s.estimated_cost || 0), 0);
          return `
            <button class="cmd-day-summary-card js-cmd-day-tab" type="button" data-day="${d.day_number}">
              <div class="cmd-day-card-top">
                <strong>Day ${d.day_number}</strong>
                <span>${escapeHtml(d.date || "")}</span>
              </div>
              <div class="cmd-day-card-title">${escapeHtml(d.headline || `Day ${d.day_number}`)}</div>
              <div class="cmd-day-card-metrics">
                <span>${attrCnt} sights</span>
                <span>${restCnt} dining</span>
                ${st.total_transit_minutes ? `<span>~${st.total_transit_minutes}m transit</span>` : ""}
                ${spend > 0 ? `<span>~${escapeHtml(formatMoneyShort(spend, "INR") || "")}</span>` : ""}
              </div>
            </button>
          `;
        })
        .join("");
      return `<div class="cmd-overview-grid">${cards}</div>`;
    }

    const dayObj = days.find((d) => Number(d.day_number) === Number(selectedDay));
    if (!dayObj) return `<div class="cmd-empty-note">No route data found for Day ${escapeHtml(selectedDay)}.</div>`;
    const st = stats.find((x) => Number(x.day_number) === Number(dayObj.day_number)) || {};
    const stops = dayObj.stops || [];
    const daySpend = st.estimated_spend ?? stops.reduce((acc, s) => acc + Number(s.estimated_cost || 0), 0);
    const transitMins = st.total_transit_minutes ?? stops.reduce((acc, s) => acc + Number(s.transit_from_prev?.estimated_minutes || 0), 0);
    const transitKm = st.total_transit_km ?? stops.reduce((acc, s) => acc + Number(s.transit_from_prev?.distance_km || 0), 0);

    const stopRows = stops
      .map((s, i) => {
        const cat = normalizeCategory(s.item_type);
        const meta = CATEGORY_META[cat] || CATEGORY_META.place;
        const hasCoords = s.latitude != null && s.longitude != null;
        const estCost = s.estimated_cost ? formatMoneyShort(s.estimated_cost, s.cost_currency || displayCurrency || "INR") : null;
        return `
          <div class="cmd-day-stop-row ${hasCoords ? "is-clickable js-cmd-fly-stop" : ""}" ${hasCoords ? `data-lat="${s.latitude}" data-lon="${s.longitude}" data-title="${escapeHtml(s.title || "")}"` : ""}>
            <span class="cmd-stop-dot" style="background:${meta.color};">${i + 1}</span>
            <div class="cmd-stop-info">
              <div class="cmd-stop-title-row">
                <strong>${escapeHtml(s.title || "Stop")}</strong>
                <span class="cmd-stop-cat">${escapeHtml(meta.label)}</span>
              </div>
              <div class="cmd-stop-sub">
                ${s.schedule_window ? `<span>🕒 ${escapeHtml(s.schedule_window)}</span>` : ""}
                ${s.transit_from_prev?.distance_km ? `<span>🧭 ${s.transit_from_prev.distance_km} km (~${s.transit_from_prev.estimated_minutes || 0}m)</span>` : ""}
                ${estCost ? `<span>💳 ~${escapeHtml(estCost)}</span>` : ""}
              </div>
            </div>
          </div>
        `;
      })
      .join("");

    return `
      <div class="cmd-day-focus-box">
        <div class="cmd-day-focus-head">
          <div>
            <h4>Day ${dayObj.day_number}: ${escapeHtml(dayObj.headline || "")}</h4>
            <p class="cmd-day-focus-sub">${escapeHtml(dayObj.date || "")}${dayObj.weather_summary ? ` · ${escapeHtml(dayObj.weather_summary)}` : ""}</p>
          </div>
          <div class="cmd-day-kpis">
            <span><strong>${Number(transitKm).toFixed(1)} km</strong> local travel</span>
            <span><strong>~${transitMins} min</strong> transit time</span>
            <span><strong>${escapeHtml(formatMoneyShort(daySpend, "INR") || "₹0")}</strong> est. daily spend</span>
          </div>
        </div>
        <div class="cmd-day-stops-list">${stopRows || "<p class='cmd-empty-note'>No stops mapped for this day.</p>"}</div>
      </div>
    `;
  }

  function buildIntelligenceSidebarHtml(guide, totalMappedCount) {
    if (!guide) {
      return `
        <aside class="cmd-intel-panel">
          <div class="cmd-intel-empty">
            <span class="cmd-kicker">AI TRAVEL INTELLIGENCE</span>
            <h4>No active trip loaded</h4>
            <p>Generate or open a trip to inspect real weather, hotel location analytics, dining picks, and transport corridors.</p>
          </div>
        </aside>
      `;
    }

    const pkg = guide.autonomous_package || {};
    const cmd = guide.command_center || {};
    const inter = cmd.intercity_route || {};
    const feas = guide.feasibility || {};
    const bd = guide.budget_breakdown || {};
    const bv = pkg.budget_verification || {};
    const hotel = pkg.selected_hotel || cmd.selected_hotel_summary || (guide.hotels && guide.hotels[0]) || null;
    const restaurants = pkg.selected_restaurants || [];
    const transport = pkg.selected_transport || null;
    const wxDays = guide.weather?.days || [];
    const firstWx = wxDays[0];

    const totalCostText = bv.total_estimated_cost_inr
      ? formatMoneyShort(bv.total_estimated_cost_inr, "INR")
      : feas.estimated_total_cost_inr
      ? formatMoneyShort(feas.estimated_total_cost_inr, "INR")
      : bd.total_budget
      ? formatMoneyShort(bd.total_budget, bd.currency || "INR")
      : "Unavailable";

    const attrCount = pkg.selected_attractions?.length
      || (guide.days_guide || []).reduce((n, d) => n + (d.stops || []).filter((s) => ["place", "attraction", "gem"].includes(normalizeCategory(s.item_type))).length, 0);

    const weatherLine = firstWx
      ? `${firstWx.condition || "Forecast"} · ${firstWx.temp_min_c ?? "--"}°–${firstWx.temp_max_c ?? "--"}°C`
      : "Live forecast unavailable";

    const transportSummary = transport
      ? `${transport.provider || transport.mode} · ${formatMoneyShort(transport.price_inr, "INR") || "Est."} (${transport.price_source || "estimated"})`
      : inter.mode
      ? `${String(inter.mode).toUpperCase()} (${inter.distance_km ? `${inter.distance_km} km` : "Route synced"})`
      : "No intercity ticket data";

    const restListHtml = restaurants.length
      ? restaurants
          .slice(0, 4)
          .map(
            (r) => `
            <li class="cmd-mini-item">
              <div>
                <strong>${escapeHtml(r.name)}</strong>
                <small>${escapeHtml(String(r.meal_slot || "dining").toUpperCase())}${r.rating ? ` · ★ ${Number(r.rating).toFixed(1)}` : ""}</small>
              </div>
              <span>${escapeHtml(formatMoneyShort(r.estimated_group_meal_inr, "INR") || r.source || "OSM")}</span>
            </li>`
          )
          .join("")
      : `<li class="cmd-empty-note">Restaurant matches will appear once local dining data loads.</li>`;

    return `
      <aside class="cmd-intel-panel" aria-label="AI Travel Intelligence">
        <div class="cmd-intel-header">
          <span class="cmd-kicker">AI TRAVEL INTELLIGENCE</span>
          <h4>${escapeHtml(guide.short_destination || guide.resolved_destination || "Trip Overview")}</h4>
          <p>${escapeHtml(guide.trip?.start_date || "")}${guide.trip?.end_date ? ` → ${escapeHtml(guide.trip.end_date)}` : ""} · ${totalMappedCount} mapped points</p>
        </div>

        <div class="cmd-kpi-grid">
          <div class="cmd-kpi-card">
            <span>Est. Trip Cost</span>
            <strong>${escapeHtml(totalCostText || "Unavailable")}</strong>
          </div>
          <div class="cmd-kpi-card">
            <span>Attractions</span>
            <strong>${attrCount} selected</strong>
          </div>
          <div class="cmd-kpi-card">
            <span>Weather</span>
            <strong>${escapeHtml(weatherLine)}</strong>
          </div>
          <div class="cmd-kpi-card">
            <span>Route Distance</span>
            <strong>${inter.distance_km ? `${inter.distance_km} km` : "Local"}</strong>
          </div>
        </div>

        <div class="cmd-intel-block">
          <h5>Transportation</h5>
          <p class="cmd-block-text">${escapeHtml(transportSummary)}</p>
          ${inter.duration_label ? `<small class="cmd-block-sub">Duration: ${escapeHtml(inter.duration_label)}</small>` : ""}
        </div>

        <div class="cmd-intel-block">
          <h5>Accommodation</h5>
          ${
            hotel
              ? `<p class="cmd-block-text"><strong>${escapeHtml(hotel.name)}</strong></p>
                 <small class="cmd-block-sub">${escapeHtml(hotel.room_type || hotel.hotel_type || "Stay")}${hotel.rating ? ` · ★ ${Number(hotel.rating).toFixed(1)}` : ""}${hotel.distance_to_attractions_km != null ? ` · ${hotel.distance_to_attractions_km} km to sights` : ""}</small>`
              : `<p class="cmd-empty-note">No verified hotel selected for this view.</p>`
          }
        </div>

        <div class="cmd-intel-block">
          <h5>Dining Recommendations</h5>
          <ul class="cmd-mini-list">${restListHtml}</ul>
        </div>
      </aside>
    `;
  }

  function render(container, waypoints, hiddenGems, destinationLabel, guideData) {
    if (!container) return;
    destroyContainer(container);

    const validWaypoints = (waypoints || []).filter((w) => w && w.latitude != null && w.longitude != null);
    const validGems = (hiddenGems || [])
      .filter((g) => g && g.latitude != null && g.longitude != null)
      .map((g) => ({
        title: g.name,
        item_type: "gem",
        latitude: g.latitude,
        longitude: g.longitude,
        address: g.location || destinationLabel,
        description: g.description,
        image_url: g.image_url,
        selection_reason: g.description,
      }));
    const stations = (guideData?.command_center?.stations || []).filter((s) => s && s.latitude != null && s.longitude != null);
    const hotel = guideData?.autonomous_package?.selected_hotel || guideData?.command_center?.selected_hotel_summary;
    const hotelPoint =
      hotel && hotel.latitude != null && hotel.longitude != null
        ? [{
            title: hotel.name,
            item_type: "hotel",
            latitude: hotel.latitude,
            longitude: hotel.longitude,
            address: hotel.address || destinationLabel,
            rating: hotel.rating,
            estimated_cost: hotel.total_cost_inr,
            cost_currency: "INR",
            price_source: hotel.price_source,
            booking_url: hotel.booking_url,
            selection_reason: `Primary stay (${hotel.distance_to_attractions_km ?? "--"} km to attractions centroid)`,
          }]
        : [];

    // Merge deduplicated points keeping explicit station/hotel/waypoint/gem types
    const allPoints = [...stations, ...hotelPoint, ...validWaypoints, ...validGems];
    const hasDestinationContext = Boolean(destinationLabel || guideData);
    if (!allPoints.length && !hasDestinationContext) {
      container.hidden = true;
      return;
    }

    container.hidden = false;
    if (!allPoints.length) {
      container.innerHTML = `
        <div class="cmd-header">
          <div>
            <span class="section-eyebrow">LAYA — INTELLIGENT TRAVEL COMMAND CENTER</span>
            <h3>${escapeHtml(destinationLabel || "Travel Command Center")}</h3>
          </div>
        </div>
        <div class="cmd-empty-state">
          <h4>No mapped coordinates available for this trip yet</h4>
          <p>Laya will not invent fake map pins or random routes. Enter a specific city or ask your AI concierge to add mapped attractions to visualize live routes here.</p>
        </div>
      `;
      return;
    }

    const inter = guideData?.command_center?.intercity_route || {};
    const daysList = guideData?.days_guide || [];
    const dispCurr = guideData?.budget_breakdown?.currency || "INR";

    const dayTabsHtml = [
      `<button class="cmd-day-pill is-active js-cmd-day-tab" type="button" data-day="all">All Days Route</button>`,
      ...daysList.map(
        (d) =>
          `<button class="cmd-day-pill js-cmd-day-tab" type="button" data-day="${d.day_number}">Day ${d.day_number}${d.date ? ` · ${escapeHtml(String(d.date).slice(5))}` : ""}</button>`
      ),
    ].join("");

    const layerCats = [
      { key: "all", label: "All Layers" },
      { key: "hotel", label: "Hotels" },
      { key: "restaurant", label: "Restaurants" },
      { key: "place", label: "Attractions" },
      { key: "transport", label: "Transport" },
      { key: "gem", label: "Hidden Gems" },
    ];
    const layerChipsHtml = layerCats
      .map(
        (c) => `<button class="cmd-layer-chip ${c.key === "all" ? "is-active" : ""} js-cmd-layer" type="button" data-layer="${c.key}">${c.label}</button>`
      )
      .join("");

    const routeBannerText = inter.origin_name && inter.destination_name
      ? `${inter.origin_name} → ${inter.destination_name}${inter.mode ? ` · ${String(inter.mode).toUpperCase()}` : ""}${inter.distance_km ? ` · ~${inter.distance_km} km` : ""}${inter.duration_label ? ` · ${inter.duration_label}` : ""}`
      : `${destinationLabel || "Destination Cartography"} · ${allPoints.length} verified points`;

    container.innerHTML = `
      <div class="cmd-header">
        <div>
          <span class="section-eyebrow">LAYA — INTELLIGENT TRAVEL COMMAND CENTER</span>
          <h3 class="cmd-title">${escapeHtml(routeBannerText)}</h3>
        </div>
        <div class="cmd-controls">
          <button id="cmd-fit-route" class="btn-outline-sm" type="button">Full Corridor</button>
          <button id="cmd-fit-dest" class="btn-outline-sm" type="button">Focus Destination</button>
          <button id="cmd-pitch-toggle" class="btn-outline-sm" type="button">3D Tilt</button>
          <button id="cmd-zoom-in" class="btn-outline-sm" type="button" aria-label="Zoom in">+</button>
          <button id="cmd-zoom-out" class="btn-outline-sm" type="button" aria-label="Zoom out">−</button>
        </div>
      </div>

      <div class="cmd-toolbar">
        <div class="cmd-timeline-tabs" role="tablist" aria-label="Daily Route Selector">${dayTabsHtml}</div>
        <div class="cmd-layer-filters" role="group" aria-label="Map Category Filters">${layerChipsHtml}</div>
      </div>

      <div class="cmd-workspace-grid">
        <div class="cmd-map-col">
          <div class="cmd-map-frame">
            <div id="cmd-map-host" class="cmd-map-host"></div>
            <div class="cmd-map-legend" aria-hidden="true">
              <span><i style="background:#C6A66B"></i>Hotel</span>
              <span><i style="background:#E2955A"></i>Dining</span>
              <span><i style="background:#36A982"></i>Attraction</span>
              <span><i style="background:#DCEBFA"></i>Station</span>
              <span><i style="background:#E5C17B"></i>Hidden Gem</span>
            </div>
          </div>
          <div id="cmd-selected-card" class="cmd-selected-card" hidden></div>
          <div id="cmd-day-detail-strip" class="cmd-day-detail-strip">${buildDayTimelineDetailHtml(guideData, "all", dispCurr)}</div>
        </div>
        ${buildIntelligenceSidebarHtml(guideData, allPoints.length)}
      </div>
    `;

    const host = container.querySelector("#cmd-map-host");
    let activeDay = "all";
    let activeLayer = "all";
    let pitched = true;
    const intercityPts = inter.points || [];

    const firstFocus = validWaypoints[0] || hotelPoint[0] || allPoints[0];
    renderSelectedInspector(container, firstFocus, dispCurr);

    let mapCtrl = null;
    const stateMarkers = [];

    const fitCoordGroup = (coords) => {
      if (!coords.length || !mapCtrl) return;
      if (coords.length === 1) {
        mapCtrl.flyTo({ center: coords[0], zoom: 13.5, pitch: pitched ? 30 : 0, duration: 750 });
        return;
      }
      const lons = coords.map((c) => c[0]);
      const lats = coords.map((c) => c[1]);
      mapCtrl.fitBounds(
        [
          [Math.min(...lons), Math.min(...lats)],
          [Math.max(...lons), Math.max(...lats)],
        ],
        { padding: 54, maxZoom: 14.5, pitch: pitched ? 28 : 0, duration: 750 }
      );
    };

    const syncMapState = (refitMode = "dest") => {
      const { intercityGeoJson, dayGeoJson, intercityCoords, dayCoords } = buildRouteFeatures(validWaypoints, activeDay, intercityPts);
      const dayStrip = container.querySelector("#cmd-day-detail-strip");
      if (dayStrip) dayStrip.innerHTML = buildDayTimelineDetailHtml(guideData, activeDay, dispCurr);

      if (mapCtrl && !mapCtrl.isFallback && typeof mapCtrl.getSource === "function") {
        const icSrc = mapCtrl.getSource("intercity-route");
        const daySrc = mapCtrl.getSource("day-route");
        if (icSrc) icSrc.setData(intercityGeoJson);
        if (daySrc) daySrc.setData(dayGeoJson);

        stateMarkers.forEach(({ marker, point }) => {
          const cat = normalizeCategory(point.item_type);
          const layerOk =
            activeLayer === "all" ||
            cat === activeLayer ||
            (activeLayer === "place" && cat === "activity");
          const dayOk =
            activeDay === "all" ||
            cat === "hotel" ||
            cat === "transport" ||
            cat === "gem" ||
            Number(point.day_number) === Number(activeDay);
          const el = marker.getElement();
          el.style.display = layerOk ? "" : "none";
          el.classList.toggle("is-dimmed", !dayOk);
        });

        if (refitMode === "corridor" && intercityCoords.length >= 2) {
          fitCoordGroup([...intercityCoords, ...dayCoords]);
        } else if (refitMode === "day" && dayCoords.length >= 1) {
          fitCoordGroup(dayCoords);
        } else {
          const destCoords = [...validWaypoints, ...hotelPoint, ...validGems].map((p) => [Number(p.longitude), Number(p.latitude)]);
          fitCoordGroup(destCoords.length ? destCoords : intercityCoords);
        }
      } else {
        const visiblePts = allPoints.filter((p) => {
          const cat = normalizeCategory(p.item_type);
          return activeLayer === "all" || cat === activeLayer || (activeLayer === "place" && cat === "activity");
        });
        renderFallbackCanvasMap(host, visiblePts.length ? visiblePts : allPoints, intercityCoords, dayCoords, (pt) => {
          renderSelectedInspector(container, pt, dispCurr);
        });
      }
    };

    const { intercityGeoJson, dayGeoJson, intercityCoords, dayCoords } = buildRouteFeatures(validWaypoints, "all", intercityPts);
    const hasMapLibre = typeof window.maplibregl !== "undefined" && typeof window.maplibregl.Map === "function";

    if (hasMapLibre) {
      try {
        const map = new window.maplibregl.Map({
          container: host,
          style: makeDarkRasterStyle(intercityGeoJson, dayGeoJson),
          center: [Number(firstFocus.longitude), Number(firstFocus.latitude)],
          zoom: 12,
          pitch: 28,
          bearing: -8,
          attributionControl: true,
        });
        map.addControl(new window.maplibregl.ScaleControl({ maxWidth: 110, unit: "metric" }), "bottom-left");
        mapCtrl = map;

        allPoints.forEach((pt, idx) => {
          const el = buildMarkerElement(pt, false, pt.order || (normalizeCategory(pt.item_type) === "place" ? idx + 1 : null));
          const popup = new window.maplibregl.Popup({ offset: 18, maxWidth: "290px", className: "cmd-gl-popup" }).setHTML(
            popupHtmlForPoint(pt, dispCurr)
          );
          const marker = new window.maplibregl.Marker({ element: el, anchor: "center" })
            .setLngLat([Number(pt.longitude), Number(pt.latitude)])
            .setPopup(popup)
            .addTo(map);
          el.addEventListener("click", () => {
            renderSelectedInspector(container, pt, dispCurr);
            map.flyTo({ center: [Number(pt.longitude), Number(pt.latitude)], zoom: Math.max(map.getZoom(), 13.5), duration: 600 });
          });
          stateMarkers.push({ marker, point: pt });
        });

        map.on("load", () => {
          const destCoords = [...validWaypoints, ...hotelPoint, ...validGems].map((p) => [Number(p.longitude), Number(p.latitude)]);
          fitCoordGroup(destCoords.length ? destCoords : intercityCoords);
        });
        instances.set(container, { map, markers: stateMarkers.map((s) => s.marker) });
      } catch (_err) {
        mapCtrl = renderFallbackCanvasMap(host, allPoints, intercityCoords, dayCoords, (pt) => {
          renderSelectedInspector(container, pt, dispCurr);
        });
        instances.set(container, { map: null, markers: [] });
      }
    } else {
      mapCtrl = renderFallbackCanvasMap(host, allPoints, intercityCoords, dayCoords, (pt) => {
        renderSelectedInspector(container, pt, dispCurr);
      });
      instances.set(container, { map: null, markers: [] });
    }

    container.addEventListener("click", (e) => {
      const dayTab = e.target.closest(".js-cmd-day-tab[data-day]");
      if (dayTab) {
        activeDay = dayTab.dataset.day;
        container.querySelectorAll(".cmd-day-pill").forEach((b) => b.classList.toggle("is-active", b.dataset.day === activeDay));
        syncMapState(activeDay === "all" ? "dest" : "day");
        return;
      }

      const layerBtn = e.target.closest(".js-cmd-layer[data-layer]");
      if (layerBtn) {
        activeLayer = layerBtn.dataset.layer;
        container.querySelectorAll(".cmd-layer-chip").forEach((b) => b.classList.toggle("is-active", b === layerBtn));
        syncMapState("dest");
        return;
      }

      const stopRow = e.target.closest(".js-cmd-fly-stop[data-lat][data-lon]");
      if (stopRow) {
        const lat = Number(stopRow.dataset.lat);
        const lon = Number(stopRow.dataset.lon);
        const matched = allPoints.find((p) => Math.abs(Number(p.latitude) - lat) < 0.0005 && Math.abs(Number(p.longitude) - lon) < 0.0005);
        if (matched) renderSelectedInspector(container, matched, dispCurr);
        if (mapCtrl && !mapCtrl.isFallback) {
          mapCtrl.flyTo({ center: [lon, lat], zoom: 14.5, pitch: pitched ? 35 : 0, duration: 700 });
        }
      }
    });

    container.querySelector("#cmd-fit-route")?.addEventListener("click", () => syncMapState("corridor"));
    container.querySelector("#cmd-fit-dest")?.addEventListener("click", () => syncMapState("dest"));
    container.querySelector("#cmd-pitch-toggle")?.addEventListener("click", (ev) => {
      pitched = !pitched;
      ev.currentTarget.textContent = pitched ? "Top View" : "3D Tilt";
      if (mapCtrl && !mapCtrl.isFallback) mapCtrl.easeTo({ pitch: pitched ? 38 : 0, duration: 450 });
    });
    container.querySelector("#cmd-zoom-in")?.addEventListener("click", () => {
      if (mapCtrl && !mapCtrl.isFallback) mapCtrl.zoomIn({ duration: 300 });
    });
    container.querySelector("#cmd-zoom-out")?.addEventListener("click", () => {
      if (mapCtrl && !mapCtrl.isFallback) mapCtrl.zoomOut({ duration: 300 });
    });
  }

  function renderShowcaseGlobe(container, onSelectDestination) {
    if (!container) return;
    const host = container.querySelector("#editorial-globe-canvas");
    const strip = container.querySelector("#editorial-globe-destinations");
    const preview = container.querySelector("#editorial-globe-preview");
    if (!host) return;
    destroyContainer(container);

    if (strip) {
      strip.innerHTML = SHOWCASE_CORRIDORS.map(
        (d, idx) => `
        <button class="globe-dest-btn ${idx === 0 ? "is-active" : ""}" type="button" data-gidx="${idx}">
          <span class="globe-dest-num">0${idx + 1}</span>
          <div>
            <strong>${escapeHtml(d.title)}</strong>
            <small>${escapeHtml(d.country)} · ${escapeHtml(d.mode)}</small>
          </div>
        </button>`
      ).join("");
    }

    const renderPreviewCard = (dest) => {
      if (!preview || !dest) return;
      const coordsText = `${Number(dest.latitude).toFixed(2)}° N, ${Number(dest.longitude).toFixed(2)}° E`;
      const mapHref = `https://www.google.com/maps/search/?api=1&query=${dest.latitude},${dest.longitude}`;
      preview.hidden = false;
      preview.innerHTML = `
        <img class="map3d-preview-img" src="${escapeHtml(dest.image_url)}" alt="${escapeHtml(dest.title)}" />
        <div class="map3d-preview-body">
          <span class="type-badge-sm">${escapeHtml(dest.originName)} → ${escapeHtml(dest.title)} · ~${dest.distanceKm} km</span>
          <h4>${escapeHtml(dest.title)}</h4>
          <p class="muted-dark">${escapeHtml(dest.description)}</p>
          <p class="cmd-popup-line">🚆 ${escapeHtml(dest.mode)} · ${escapeHtml(dest.durationLabel)}</p>
          <p class="cmd-popup-line">✈️ Gateway: ${escapeHtml(dest.hubName)} · ${escapeHtml(coordsText)}</p>
          <div class="guide-stop-links">
            <button class="btn-orange-sm js-globe-plan-btn" type="button" data-place="${escapeHtml(dest.plan_query)}">Plan in Command Center →</button>
            <a class="btn-outline-sm" href="${mapHref}" target="_blank" rel="noopener">Open Maps ↗</a>
          </div>
        </div>
      `;
    };

    const corridorGeoJson = (dest) => {
      const arc = buildSmoothArcCoords([dest.originCoords, dest.hubCoords, [dest.longitude, dest.latitude]]);
      return {
        type: "FeatureCollection",
        features: [{ type: "Feature", geometry: { type: "LineString", coordinates: arc } }],
      };
    };

    let activeDest = SHOWCASE_CORRIDORS[0];
    renderPreviewCard(activeDest);

    let mapCtrl = null;
    let corridorMarkers = [];

    const mountCorridorPins = (dest) => {
      corridorMarkers.forEach((m) => m.remove());
      corridorMarkers = [];
      if (!mapCtrl || mapCtrl.isFallback) return;
      const nodes = [
        { title: `Departure: ${dest.originName}`, longitude: dest.originCoords[0], latitude: dest.originCoords[1], item_type: "transport" },
        { title: `Transit Hub: ${dest.hubName}`, longitude: dest.hubCoords[0], latitude: dest.hubCoords[1], item_type: "transport" },
        { title: dest.title, longitude: dest.longitude, latitude: dest.latitude, item_type: "place" },
      ];
      nodes.forEach((n) => {
        const el = buildMarkerElement(n, false, null);
        const mk = new window.maplibregl.Marker({ element: el, anchor: "center" })
          .setLngLat([n.longitude, n.latitude])
          .addTo(mapCtrl);
        corridorMarkers.push(mk);
      });
    };

    const focusCorridor = (dest) => {
      activeDest = dest;
      renderPreviewCard(dest);
      const pts = [dest.originCoords, dest.hubCoords, [dest.longitude, dest.latitude]];
      if (mapCtrl && !mapCtrl.isFallback) {
        const src = mapCtrl.getSource("intercity-route");
        if (src) src.setData(corridorGeoJson(dest));
        mountCorridorPins(dest);
        const lons = pts.map((c) => c[0]);
        const lats = pts.map((c) => c[1]);
        mapCtrl.fitBounds(
          [
            [Math.min(...lons), Math.min(...lats)],
            [Math.max(...lons), Math.max(...lats)],
          ],
          { padding: 52, maxZoom: 6.5, pitch: 24, duration: 850 }
        );
      } else {
        const fallbackPts = [
          { title: dest.originName, longitude: dest.originCoords[0], latitude: dest.originCoords[1], item_type: "transport" },
          { title: dest.hubName, longitude: dest.hubCoords[0], latitude: dest.hubCoords[1], item_type: "transport" },
          { title: dest.title, longitude: dest.longitude, latitude: dest.latitude, item_type: "place" },
        ];
        renderFallbackCanvasMap(host, fallbackPts, buildSmoothArcCoords(pts), [], null);
      }
    };

    const hasMapLibre = typeof window.maplibregl !== "undefined" && typeof window.maplibregl.Map === "function";
    if (hasMapLibre) {
      try {
        const map = new window.maplibregl.Map({
          container: host,
          style: makeDarkRasterStyle(corridorGeoJson(activeDest), null),
          center: [82.0, 21.0],
          zoom: 3.8,
          pitch: 24,
        });
        mapCtrl = map;
        map.on("load", () => focusCorridor(activeDest));
        instances.set(container, { map, markers: corridorMarkers });
      } catch (_err) {
        focusCorridor(activeDest);
      }
    } else {
      focusCorridor(activeDest);
    }

    container.addEventListener("click", (e) => {
      const btn = e.target.closest(".globe-dest-btn[data-gidx]");
      if (btn) {
        container.querySelectorAll(".globe-dest-btn").forEach((b) => b.classList.toggle("is-active", b === btn));
        const dest = SHOWCASE_CORRIDORS[Number(btn.dataset.gidx)];
        if (dest) focusCorridor(dest);
        return;
      }
      const planBtn = e.target.closest(".js-globe-plan-btn[data-place]");
      if (planBtn && typeof onSelectDestination === "function") {
        onSelectDestination(planBtn.dataset.place);
      }
    });
  }

  window.LayaTravelMap3D = {
    render,
    renderShowcaseGlobe,
    destroy: destroyContainer,
  };
})();
