/**
 * Laya 3D Earth & Route Visualizer (Three.js)
 * Dark Nature Luxury Studio:
 *   - Deep Canopy Background (#101C18) & Realistic Earth Lighting
 *   - Glowing Emerald (#36A982) Destination Markers & Gold (#C6A66B) Highlights
 *   - Animated Great-Circle Flight Routes & Cinematic Camera Transitions
 */
(function () {
  const FALLBACK_IMAGES = {
    hotel: "/static/assets/dest-jaipur.jpg",
    place: "/static/assets/dest-munnar.jpg",
    restaurant: "/static/assets/dest-tokyo.jpg",
    gem: "/static/assets/dest-goa.jpg",
  };

  const GLOBAL_SHOWCASE_DESTINATIONS = [
    {
      title: "Sikkim & Kanchenjunga",
      country: "India",
      item_type: "place",
      latitude: 27.33,
      longitude: 88.61,
      image_url: "/static/assets/hero-travel.jpg",
      description: "High Himalayan passes, glacial lakes, and cliffside monasteries.",
      plan_query: "Sikkim, India — alpine lakes, monasteries, and mountain viewpoints",
    },
    {
      title: "Goa Coastline",
      country: "India",
      item_type: "place",
      latitude: 15.3,
      longitude: 74.08,
      image_url: "/static/assets/dest-goa.jpg",
      description: "Quiet Arabian Sea coves, laterite forts, and lantern-lit heritage lanes.",
      plan_query: "Goa, India — quiet beaches, forts, and coastal seafood",
    },
    {
      title: "Munnar Tea Valleys",
      country: "Kerala, India",
      item_type: "place",
      latitude: 10.08,
      longitude: 77.05,
      image_url: "/static/assets/dest-munnar.jpg",
      description: "Misty emerald ridges, silver cascades, and high-estate bungalows.",
      plan_query: "Munnar, Kerala — misty tea hills, waterfalls, and nature trails",
    },
    {
      title: "Jaipur Royal Citadel",
      country: "Rajasthan, India",
      item_type: "place",
      latitude: 26.91,
      longitude: 75.78,
      image_url: "/static/assets/dest-jaipur.jpg",
      description: "Warm sandstone ramparts, gilded courtyards, and desert twilight.",
      plan_query: "Jaipur, India — royal forts, palaces, and local markets",
    },
    {
      title: "Tokyo & Mount Fuji",
      country: "Japan",
      item_type: "place",
      latitude: 35.68,
      longitude: 139.69,
      image_url: "/static/assets/dest-tokyo.jpg",
      description: "Quiet cedar shrines framed against electric nocturnal skylines.",
      plan_query: "Tokyo, Japan — vibrant districts, temples, and street food",
    },
  ];

  const instances = new WeakMap();

  function latLonToVec3(lat, lon, radius, THREE) {
    const phi = (90 - Number(lat)) * (Math.PI / 180);
    const theta = (Number(lon) + 180) * (Math.PI / 180);
    return new THREE.Vector3(
      -radius * Math.sin(phi) * Math.cos(theta),
      radius * Math.cos(phi),
      radius * Math.sin(phi) * Math.sin(theta)
    );
  }

  function destroyContainer(container) {
    const prev = instances.get(container);
    if (!prev) return;
    if (prev.rafId) window.cancelAnimationFrame(prev.rafId);
    if (prev.renderer) prev.renderer.dispose();
    instances.delete(container);
  }

  function showMarkerPreview(wp, container, options = {}) {
    const card = container.querySelector(options.previewSelector || "#map3d-selected-card");
    if (!card || !wp) return;
    const imgUrl = wp.image_url || FALLBACK_IMAGES[wp.item_type] || FALLBACK_IMAGES.place;
    const coordsText = `${Number(wp.latitude).toFixed(2)}° N, ${Number(wp.longitude).toFixed(2)}° E`;
    const mapHref = `https://www.google.com/maps/search/?api=1&query=${wp.latitude},${wp.longitude}`;
    card.hidden = false;
    card.innerHTML = `
      <img class="map3d-preview-img" src="${imgUrl}" alt="${wp.title || "Destination"}" />
      <div class="map3d-preview-body">
        <span class="type-badge-sm">${wp.day_number ? `DAY ${String(wp.day_number).padStart(2, "0")}` : wp.country ? wp.country.toUpperCase() : "CURATED"} · ${coordsText}</span>
        <h4>${wp.title || "Waypoint"}</h4>
        <p class="muted-dark">${wp.address || wp.description || coordsText}</p>
        <div class="guide-stop-links">
          ${
            options.onSelectDestination
              ? `<button class="btn-orange-sm js-globe-plan-btn" type="button" data-place="${wp.plan_query || wp.title}">Plan Here →</button>`
              : `<button class="btn-orange-sm js-map3d-gems-btn" type="button" data-lat="${wp.latitude}" data-lon="${wp.longitude}">Nearby Gems</button>`
          }
          <a class="btn-outline-sm" href="${mapHref}" target="_blank" rel="noopener">Open Maps ↗</a>
        </div>
      </div>
    `;
  }

  function mountGlobe(host, points, curvePairs, container, options = {}) {
    const THREE = window.THREE;
    if (!THREE || !host) return null;

    destroyContainer(container);
    const width = Math.max(320, host.clientWidth || 720);
    const height = options.height || 380;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x101c18);
    scene.fog = new THREE.FogExp2(0x101c18, 0.085);
    const camera = new THREE.PerspectiveCamera(40, width / height, 0.1, 100);
    camera.position.z = options.initialZoom || 2.85;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    host.innerHTML = "";
    host.appendChild(renderer.domElement);

    // Realistic Atmospheric Earth Studio Lighting:
    // Moonlight key + Emerald atmospheric bounce + Warm Gold solar rim
    scene.add(new THREE.AmbientLight(0xa0b1a6, 0.42));
    const keyLight = new THREE.DirectionalLight(0xf1f0e8, 1.15);
    keyLight.position.set(4.5, 3.2, 4.2);
    scene.add(keyLight);
    const emeraldFill = new THREE.DirectionalLight(0x36a982, 0.72);
    emeraldFill.position.set(-4.2, 2.4, 2.5);
    scene.add(emeraldFill);
    const goldRim = new THREE.DirectionalLight(0xc6a66b, 0.95);
    goldRim.position.set(-4.5, -2.5, -3.5);
    scene.add(goldRim);

    const globeGroup = new THREE.Group();
    scene.add(globeGroup);

    const R = 1.08;
    const earthMat = new THREE.MeshPhongMaterial({
      color: 0x172923,
      emissive: 0x091310,
      specular: 0x36a982,
      shininess: 26,
    });
    globeGroup.add(new THREE.Mesh(new THREE.SphereGeometry(R, 56, 42), earthMat));

    // Subtle Emerald Cartographic Graticule
    const wireMat = new THREE.MeshBasicMaterial({
      color: 0x36a982,
      wireframe: true,
      transparent: true,
      opacity: 0.14,
    });
    globeGroup.add(new THREE.Mesh(new THREE.SphereGeometry(R * 1.003, 30, 20), wireMat));

    // Dual-Layer Atmospheric Rim Halo (Emerald Inner + Soft Outer Canopy)
    const haloInnerMat = new THREE.MeshBasicMaterial({
      color: 0x36a982,
      transparent: true,
      opacity: 0.12,
      side: THREE.BackSide,
    });
    globeGroup.add(new THREE.Mesh(new THREE.SphereGeometry(R * 1.08, 36, 28), haloInnerMat));
    const haloOuterMat = new THREE.MeshBasicMaterial({
      color: 0xc6a66b,
      transparent: true,
      opacity: 0.04,
      side: THREE.BackSide,
    });
    globeGroup.add(new THREE.Mesh(new THREE.SphereGeometry(R * 1.14, 36, 28), haloOuterMat));

    // Celestial Ambient Starfield
    const starPositions = new Float32Array(280 * 3);
    for (let i = 0; i < 280; i += 1) {
      const r = 3.6 + Math.random() * 4.8;
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      starPositions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      starPositions[i * 3 + 1] = r * Math.cos(phi);
      starPositions[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
    }
    const starGeo = new THREE.BufferGeometry();
    starGeo.setAttribute("position", new THREE.BufferAttribute(starPositions, 3));
    scene.add(
      new THREE.Points(
        starGeo,
        new THREE.PointsMaterial({ color: 0xf1f0e8, size: 0.017, transparent: true, opacity: 0.42 })
      )
    );

    const markers = [];
    const pulseHalos = [];
    const pinGeo = new THREE.SphereGeometry(0.024, 16, 16);
    const auraGeo = new THREE.SphereGeometry(0.044, 16, 16);
    const ringGeo = new THREE.RingGeometry(0.038, 0.05, 28);

    points.forEach((wp, idx) => {
      const pos = latLonToVec3(wp.latitude, wp.longitude, R * 1.018, THREE);
      const isGem = wp.item_type === "gem";
      const color = isGem ? 0xc6a66b : 0x36a982;
      const glowColor = isGem ? 0xdec088 : 0x58c79f;

      const pinMesh = new THREE.Mesh(pinGeo, new THREE.MeshBasicMaterial({ color: glowColor }));
      pinMesh.position.copy(pos);
      pinMesh.userData = { waypoint: wp };
      globeGroup.add(pinMesh);
      markers.push(pinMesh);

      const auraMesh = new THREE.Mesh(
        auraGeo,
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.28 })
      );
      auraMesh.position.copy(pos);
      globeGroup.add(auraMesh);

      const ringMesh = new THREE.Mesh(
        ringGeo,
        new THREE.MeshBasicMaterial({ color: glowColor, side: THREE.DoubleSide, transparent: true, opacity: 0.72 })
      );
      ringMesh.position.copy(pos.clone().multiplyScalar(1.004));
      ringMesh.lookAt(pos.clone().multiplyScalar(2));
      globeGroup.add(ringMesh);
      pulseHalos.push({ mesh: ringMesh, phase: idx * 0.7 });
    });

    const pulsePoints = [];
    for (let i = 0; i < curvePairs.length - 1; i += 1) {
      const startVec = latLonToVec3(curvePairs[i].latitude, curvePairs[i].longitude, R * 1.02, THREE);
      const endVec = latLonToVec3(curvePairs[i + 1].latitude, curvePairs[i + 1].longitude, R * 1.02, THREE);
      const dist = startVec.distanceTo(endVec);
      if (dist < 0.002) continue;
      const mid = startVec.clone().add(endVec).multiplyScalar(0.5).normalize().multiplyScalar(R + Math.min(0.45, dist * 0.44 + 0.11));
      const curve = new THREE.QuadraticBezierCurve3(startVec, mid, endVec);
      const arcColor = i % 2 === 0 ? 0x36a982 : 0xc6a66b;
      globeGroup.add(
        new THREE.Mesh(
          new THREE.TubeGeometry(curve, 40, 0.0048, 6, false),
          new THREE.MeshBasicMaterial({ color: arcColor, transparent: true, opacity: 0.88 })
        )
      );
      const pulseDot = new THREE.Mesh(
        new THREE.SphereGeometry(0.017, 12, 12),
        new THREE.MeshBasicMaterial({ color: 0xf1f0e8 })
      );
      globeGroup.add(pulseDot);
      pulsePoints.push({ curve, mesh: pulseDot, offset: (i * 0.25) % 1 });
    }

    const instState = {
      renderer,
      rafId: 0,
      isDragging: false,
      prevX: 0,
      prevY: 0,
      targetRotY: -((Number(points[0].longitude) + 90) * (Math.PI / 180)),
      targetRotX: Math.max(-1.05, Math.min(1.05, Number(points[0].latitude) * (Math.PI / 180) * 0.8)),
      targetZoom: options.initialZoom || 2.85,
      autoSpin: true,
    };
    globeGroup.rotation.set(instState.targetRotX, instState.targetRotY, 0);

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const domEl = renderer.domElement;

    domEl.addEventListener("pointerdown", (ev) => {
      instState.isDragging = true;
      instState.prevX = ev.clientX;
      instState.prevY = ev.clientY;
    });
    window.addEventListener("pointerup", () => {
      instState.isDragging = false;
    });
    domEl.addEventListener("pointermove", (ev) => {
      if (!instState.isDragging) return;
      const dx = ev.clientX - instState.prevX;
      const dy = ev.clientY - instState.prevY;
      instState.prevX = ev.clientX;
      instState.prevY = ev.clientY;
      instState.targetRotY += dx * 0.0075;
      instState.targetRotX = Math.max(-1.2, Math.min(1.2, instState.targetRotX + dy * 0.0075));
      instState.autoSpin = false;
    });
    domEl.addEventListener("click", (ev) => {
      const rect = domEl.getBoundingClientRect();
      pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(markers, false);
      if (hits.length && hits[0].object?.userData?.waypoint) {
        const wp = hits[0].object.userData.waypoint;
        instState.targetRotY = -((Number(wp.longitude) + 90) * (Math.PI / 180));
        instState.targetRotX = Math.max(-1.05, Math.min(1.05, Number(wp.latitude) * (Math.PI / 180) * 0.8));
        instState.autoSpin = false;
        showMarkerPreview(wp, container, options);
      }
    });
    domEl.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        instState.targetZoom = Math.max(1.8, Math.min(4.6, instState.targetZoom + ev.deltaY * 0.0016));
      },
      { passive: false }
    );

    const startTime = performance.now();
    const animate = () => {
      instState.rafId = window.requestAnimationFrame(animate);
      const now = performance.now();
      const t = (now - startTime) * 0.00042;
      const pulseClock = (now - startTime) * 0.003;
      if (instState.autoSpin && !instState.isDragging) {
        instState.targetRotY += 0.0018;
      }
      globeGroup.rotation.x += (instState.targetRotX - globeGroup.rotation.x) * 0.075;
      globeGroup.rotation.y += (instState.targetRotY - globeGroup.rotation.y) * 0.075;
      camera.position.z += (instState.targetZoom - camera.position.z) * 0.095;
      for (const h of pulseHalos) {
        const s = 1 + 0.22 * Math.sin(pulseClock + h.phase);
        h.mesh.scale.set(s, s, 1);
      }
      for (const p of pulsePoints) {
        p.mesh.position.copy(p.curve.getPoint((t + p.offset) % 1));
      }
      renderer.render(scene, camera);
    };
    animate();
    instances.set(container, instState);
    return instState;
  }

  function render(container, waypoints, hiddenGems, destinationLabel) {
    if (!container) return;
    const validWaypoints = (waypoints || []).filter((w) => w && w.latitude != null && w.longitude != null);
    const validGems = (hiddenGems || [])
      .filter((g) => g && g.latitude != null && g.longitude != null)
      .map((g) => ({
        title: g.name,
        item_type: "gem",
        latitude: g.latitude,
        longitude: g.longitude,
        address: g.location,
        description: g.description,
        image_url: g.image_url,
      }));
    const allPoints = [...validWaypoints, ...validGems];
    if (!allPoints.length) {
      container.hidden = true;
      destroyContainer(container);
      return;
    }

    container.hidden = false;
    const pillButtons = validWaypoints
      .slice(0, 12)
      .map(
        (wp, i) =>
          `<button class="map3d-stop-pill" type="button" data-wp-idx="${i}"><strong>${String(wp.order || i + 1).padStart(2, "0")}</strong> ${wp.title || "Stop"}</button>`
      )
      .join("");

    container.innerHTML = `
      <div class="map3d-head">
        <div>
          <span class="section-eyebrow">INTERACTIVE 3D ROUTE GLOBE</span>
          <h3 style="margin:2px 0;">${destinationLabel || "Journey Cartography"} (${allPoints.length} stops)</h3>
        </div>
        <div class="map3d-controls">
          <button id="map3d-zoom-in" class="btn-outline-sm" type="button" aria-label="Zoom in">+</button>
          <button id="map3d-zoom-out" class="btn-outline-sm" type="button" aria-label="Zoom out">−</button>
          <button id="map3d-spin-toggle" class="btn-outline-sm" type="button">Pause Rotation</button>
          <button id="map3d-reset" class="btn-outline-sm" type="button">Center Route</button>
        </div>
      </div>
      <div class="map3d-stage-wrap">
        <div id="map3d-canvas-host" class="map3d-canvas-host"></div>
        <div id="map3d-selected-card" class="map3d-selected-card" hidden></div>
      </div>
      <div class="map3d-pills-row">${pillButtons}</div>
    `;

    showMarkerPreview(allPoints[0], container);
    const inst = mountGlobe(
      container.querySelector("#map3d-canvas-host"),
      allPoints,
      validWaypoints.length >= 2 ? validWaypoints : allPoints,
      container,
      { height: 360, initialZoom: 2.7 }
    );

    container.addEventListener("click", (e) => {
      const pill = e.target.closest(".map3d-stop-pill[data-wp-idx]");
      if (pill && inst) {
        const wp = allPoints[Number(pill.dataset.wpIdx)];
        if (wp) {
          inst.targetRotY = -((Number(wp.longitude) + 90) * (Math.PI / 180));
          inst.targetRotX = Math.max(-1.05, Math.min(1.05, Number(wp.latitude) * (Math.PI / 180) * 0.8));
          inst.autoSpin = false;
          showMarkerPreview(wp, container);
        }
      }
    });

    container.querySelector("#map3d-zoom-in")?.addEventListener("click", () => {
      if (inst) inst.targetZoom = Math.max(1.8, inst.targetZoom - 0.35);
    });
    container.querySelector("#map3d-zoom-out")?.addEventListener("click", () => {
      if (inst) inst.targetZoom = Math.min(4.6, inst.targetZoom + 0.35);
    });
    container.querySelector("#map3d-spin-toggle")?.addEventListener("click", (ev) => {
      if (!inst) return;
      inst.autoSpin = !inst.autoSpin;
      ev.currentTarget.textContent = inst.autoSpin ? "Pause Rotation" : "Resume Rotation";
    });
    container.querySelector("#map3d-reset")?.addEventListener("click", () => {
      if (!inst) return;
      inst.targetZoom = 2.7;
      inst.targetRotY = -((Number(allPoints[0].longitude) + 90) * (Math.PI / 180));
      inst.targetRotX = Math.max(-1.05, Math.min(1.05, Number(allPoints[0].latitude) * (Math.PI / 180) * 0.8));
    });
  }

  function renderShowcaseGlobe(container, onSelectDestination) {
    if (!container) return;
    const host = container.querySelector("#editorial-globe-canvas");
    const strip = container.querySelector("#editorial-globe-destinations");
    if (!host) return;

    if (strip) {
      strip.innerHTML = GLOBAL_SHOWCASE_DESTINATIONS.map(
        (d, idx) => `
        <button class="globe-dest-btn ${idx === 0 ? "is-active" : ""}" type="button" data-gidx="${idx}">
          <span class="globe-dest-num">0${idx + 1}</span>
          <div>
            <strong>${d.title}</strong>
            <small>${d.country}</small>
          </div>
        </button>`
      ).join("");
    }

    const opts = {
      height: 430,
      initialZoom: 2.75,
      previewSelector: "#editorial-globe-preview",
      onSelectDestination,
    };
    showMarkerPreview(GLOBAL_SHOWCASE_DESTINATIONS[0], container, opts);
    const inst = mountGlobe(host, GLOBAL_SHOWCASE_DESTINATIONS, GLOBAL_SHOWCASE_DESTINATIONS, container, opts);

    container.addEventListener("click", (e) => {
      const btn = e.target.closest(".globe-dest-btn[data-gidx]");
      if (btn && inst) {
        container.querySelectorAll(".globe-dest-btn").forEach((b) => b.classList.toggle("is-active", b === btn));
        const dest = GLOBAL_SHOWCASE_DESTINATIONS[Number(btn.dataset.gidx)];
        if (dest) {
          inst.targetRotY = -((Number(dest.longitude) + 90) * (Math.PI / 180));
          inst.targetRotX = Math.max(-1.05, Math.min(1.05, Number(dest.latitude) * (Math.PI / 180) * 0.8));
          inst.autoSpin = false;
          showMarkerPreview(dest, container, opts);
        }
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
    destroy: () => {},
  };
})();
