/**
 * Laya "Around the World" 4-Second Continuous Cinematic Intro & Interactive 3D Earth (Three.js + GSAP)
 *
 * Timeline (4.00s continuous sequence):
 *   Phase 1 (0.00s - 1.00s): Travel Postcards (Mountains, Beach, European Street, Waterfall Forest)
 *   Phase 2 (1.00s - 1.50s): The Journey Begins (3D Airplane, glowing route, rotating postcards, clouds)
 *   Phase 3 (1.50s - 2.00s): Transformation (Postcards -> glowing travel particles -> 3D Earth + orbiting plane)
 *   Phase 4 (2.00s - 3.00s): World Exploration (Camera zoom, illuminated markers, intercontinental flight arcs, clouds)
 *   Phase 5 (3.00s - 4.00s): Destination Reveal (Full-screen real destination photo, staggered heading & CTA)
 *
 * Preserves window.LayaIntro.{start, skip}, interactive 3D Globe exploration, hover zoom, click preview, and cursor parallax.
 */
(function () {
  const THEMES = [
    { id: "sea", index: "01", title: "Coastal Escapes", subtitle: "Deep ocean shores & twilight horizons", accentHex: 0x36a982, bgHex: 0x101c18 },
    { id: "jungle", index: "02", title: "Alpine & Forests", subtitle: "Misty peaks, waterfalls & deep canopy trails", accentHex: 0x36a982, bgHex: 0x172923 },
    { id: "safari", index: "03", title: "Global Wonders", subtitle: "Golden light & timeless landmarks", accentHex: 0xc6a66b, bgHex: 0x172923 },
    { id: "metro", index: "04", title: "Historic & Modern Cities", subtitle: "Lantern avenues & nocturnal skylines", accentHex: 0x58c79f, bgHex: 0x101c18 },
  ];

  // Phase 1 Postcards (0.00s, 0.25s, 0.50s, 0.75s)
  const POSTCARD_DESTINATIONS = [
    {
      id: "swiss-alps",
      name: "Snow-Covered Alps",
      country: "Zermatt, Switzerland",
      category: "Mountains",
      chapter: "jungle",
      lat: 46.02,
      lon: 7.75,
      flyFrom: [-5.8, 3.6, -2.5],
      orbitRadius: 4.35,
      orbitAngle: 0.35,
      orbitY: 1.0,
      planQuery: "Zermatt, Switzerland — snow-covered alpine peaks, scenic mountain railways, and glacier trails",
      desc: "Towering snow-capped Matterhorn peaks, crisp alpine air, and panoramic mountain railways.",
      tags: ["Snow Peaks", "Scenic Rail", "Glacier Views"],
      imageUrl: "https://thumb.wikimedia.org/wikipedia/commons/thumb/d/dc/Matterhorn_above_Zermatt_photo_by_Svein-Magne_Tunli_-_tunliweb.no.jpg/1280px-Matterhorn_above_Zermatt_photo_by_Svein-Magne_Tunli_-_tunliweb.no.jpg",
      fallbackUrl: "/static/assets/hero-travel.jpg",
    },
    {
      id: "tropical-beach",
      name: "Tropical Blue-Water Beach",
      country: "Island Lagoons",
      category: "Beaches",
      chapter: "sea",
      lat: 4.17,
      lon: 73.5,
      flyFrom: [5.8, 3.4, -2.2],
      orbitRadius: 4.5,
      orbitAngle: 1.25,
      orbitY: -0.7,
      planQuery: "Maldives — tropical blue-water beaches, coral reefs, and sunset coastal stays",
      desc: "Crystal-clear turquoise lagoons, swaying palms, and warm golden shorelines.",
      tags: ["Turquoise Sea", "Coral Reefs", "Sunset Shore"],
      imageUrl: "https://thumb.wikimedia.org/wikipedia/commons/thumb/0/07/DFC_0115_A_peaceful_tropical_beach_with_golden_sand_swaying_palm_trees_and_calm_turquoise_waters_under_a_blue_sky_mountains_rising_in_the_distance.jpg/1280px-DFC_0115_A_peaceful_tropical_beach_with_golden_sand_swaying_palm_trees_and_calm_turquoise_waters_under_a_blue_sky_mountains_rising_in_the_distance.jpg",
      fallbackUrl: "/static/assets/dest-goa.jpg",
    },
    {
      id: "european-streets",
      name: "European Cobblestone Streets",
      country: "Portugal",
      category: "City Streets",
      chapter: "metro",
      lat: 38.72,
      lon: -9.14,
      flyFrom: [-5.6, -3.3, -2.0],
      orbitRadius: 4.35,
      orbitAngle: 2.25,
      orbitY: 0.85,
      planQuery: "Lisbon, Portugal — historic cobblestone streets, charming cafes, and coastal viewpoints",
      desc: "Sunlit cobblestone alleys, pastel facades, artisan cafes, and timeless European charm.",
      tags: ["Old Town", "Street Cafes", "Architecture"],
      imageUrl: "https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e9/A_View_of_Traditional_Portuguese_Buildings_with_Yellow_Umbrellas_and_People_on_a_Cobblestone_Street_%2855245786212%29.jpg/1280px-A_View_of_Traditional_Portuguese_Buildings_with_Yellow_Umbrellas_and_People_on_a_Cobblestone_Street_%2855245786212%29.jpg",
      fallbackUrl: "/static/assets/dest-jaipur.jpg",
    },
    {
      id: "waterfall-forest",
      name: "Waterfalls & Lush Forests",
      country: "Plitvice, Croatia",
      category: "Forests",
      chapter: "jungle",
      lat: 44.86,
      lon: 15.58,
      flyFrom: [5.6, -3.3, -2.3],
      orbitRadius: 4.5,
      orbitAngle: 3.15,
      orbitY: -0.85,
      planQuery: "Plitvice Lakes, Croatia — emerald waterfalls, wooden boardwalks, and lush green forests",
      desc: "Cascading turquoise waterfalls flowing through emerald woodland trails and misty valleys.",
      tags: ["Waterfalls", "Emerald Forest", "Nature Trails"],
      imageUrl: "https://thumb.wikimedia.org/wikipedia/commons/thumb/3/39/View_in_Plitvice_Lakes_National_Park.jpg/1280px-View_in_Plitvice_Lakes_National_Park.jpg",
      fallbackUrl: "/static/assets/dest-munnar.jpg",
    },
  ];

  // Additional Global Destinations orbiting the 3D Earth in Interactive Explore Mode
  const EXTRA_GLOBE_DESTINATIONS = [
    {
      id: "paris-eiffel",
      name: "Paris & Eiffel Tower",
      country: "France",
      category: "Landmarks",
      chapter: "metro",
      lat: 48.85,
      lon: 2.35,
      orbitRadius: 4.4,
      orbitAngle: 4.05,
      orbitY: 0.95,
      planQuery: "Paris, France — Eiffel Tower, art museums, Seine river walks, and cafes",
      desc: "Golden-hour boulevards along the Seine, world-class museums, and iconic landmarks.",
      tags: ["Eiffel Tower", "Art & Cafes", "River Walk"],
      imageUrl: "https://thumb.wikimedia.org/wikipedia/commons/thumb/8/85/Tour_Eiffel_Wikimedia_Commons_%28cropped%29.jpg/1280px-Tour_Eiffel_Wikimedia_Commons_%28cropped%29.jpg",
      fallbackUrl: "/static/assets/dest-jaipur.jpg",
    },
    {
      id: "tokyo-shinjuku",
      name: "Tokyo Skyline",
      country: "Japan",
      category: "Cities",
      chapter: "metro",
      lat: 35.68,
      lon: 139.69,
      orbitRadius: 4.3,
      orbitAngle: 4.85,
      orbitY: -0.6,
      planQuery: "Tokyo, Japan — vibrant districts, historic shrines, and street food",
      desc: "Illuminated skylines, peaceful shrines, and world-renowned culinary streets.",
      tags: ["Skyline", "Street Food", "Shrines"],
      imageUrl: "https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b2/Skyscrapers_of_Shinjuku_2009_January.jpg/1280px-Skyscrapers_of_Shinjuku_2009_January.jpg",
      fallbackUrl: "/static/assets/dest-tokyo.jpg",
    },
    {
      id: "serengeti-safari",
      name: "Serengeti Savanna",
      country: "Tanzania",
      category: "Safari",
      chapter: "safari",
      lat: -2.33,
      lon: 34.83,
      orbitRadius: 4.55,
      orbitAngle: 5.5,
      orbitY: 0.7,
      planQuery: "Serengeti, Tanzania — golden savanna sunsets, wildlife reserves, and eco lodges",
      desc: "Vast golden plains, acacia horizons, and extraordinary wildlife encounters.",
      tags: ["Wildlife", "Savanna Sunset", "Eco Lodges"],
      imageUrl: "https://thumb.wikimedia.org/wikipedia/commons/thumb/e/e8/Serengeti_sunset-1001.jpg/1280px-Serengeti_sunset-1001.jpg",
      fallbackUrl: "/static/assets/hero-travel.jpg",
    },
    {
      id: "santorini-oia",
      name: "Oia, Santorini",
      country: "Greece",
      category: "Landscapes",
      chapter: "sea",
      lat: 36.46,
      lon: 25.37,
      orbitRadius: 4.45,
      orbitAngle: 6.1,
      orbitY: -0.8,
      planQuery: "Santorini, Greece — whitewashed Oia cliffs, Aegean sunsets, and coastal dining",
      desc: "Cliffside Aegean terraces glowing beneath golden Mediterranean twilight skies.",
      tags: ["Aegean Sunset", "Caldera Views", "Island Dining"],
      imageUrl: "https://thumb.wikimedia.org/wikipedia/commons/thumb/8/82/Oia%2C_Santorini_HDR_sunset.jpg/1280px-Oia%2C_Santorini_HDR_sunset.jpg",
      fallbackUrl: "/static/assets/dest-goa.jpg",
    },
  ];

  const ALL_DESTINATIONS = [...POSTCARD_DESTINATIONS, ...EXTRA_GLOBE_DESTINATIONS];
  const EARTH_TEXTURE_URL =
    "https://thumb.wikimedia.org/wikipedia/commons/thumb/9/91/Land_shallow_topo_2048.jpg/1280px-Land_shallow_topo_2048.jpg";

  let activeCleanup = null;

  function createFallbackCanvasTexture(THREE, title, accentHex) {
    const canvas = document.createElement("canvas");
    canvas.width = 640;
    canvas.height = 440;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      const grad = ctx.createLinearGradient(0, 0, 640, 440);
      grad.addColorStop(0, "#113323");
      grad.addColorStop(1, `#${accentHex.toString(16).padStart(6, "0")}`);
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, 640, 440);
      ctx.fillStyle = "#faf6ee";
      ctx.font = "700 30px system-ui, sans-serif";
      ctx.fillText(title, 36, 365);
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.needsUpdate = true;
    return tex;
  }

  function createGlobeFallbackTexture(THREE) {
    const canvas = document.createElement("canvas");
    canvas.width = 1024;
    canvas.height = 512;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      const grad = ctx.createLinearGradient(0, 0, 0, 512);
      grad.addColorStop(0, "#0b3b5b");
      grad.addColorStop(0.5, "#115e82");
      grad.addColorStop(1, "#09304a");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, 1024, 512);
      ctx.fillStyle = "#228558";
      [
        [185, 130, 155, 125],
        [275, 300, 95, 135],
        [490, 130, 195, 115],
        [525, 265, 115, 145],
        [720, 150, 185, 135],
        [815, 345, 95, 75],
      ].forEach(([x, y, rx, ry]) => {
        ctx.beginPath();
        ctx.ellipse(x, y, rx * 0.56, ry * 0.56, 0.25, 0, Math.PI * 2);
        ctx.fill();
      });
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.needsUpdate = true;
    return tex;
  }

  function createEarthCloudTexture(THREE) {
    const canvas = document.createElement("canvas");
    canvas.width = 1024;
    canvas.height = 512;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.clearRect(0, 0, 1024, 512);
      for (let i = 0; i < 150; i++) {
        const x = Math.random() * 1024;
        const y = 40 + Math.random() * 432;
        const rx = 24 + Math.random() * 75;
        const ry = 8 + Math.random() * 20;
        const grad = ctx.createRadialGradient(x, y, 2, x, y, rx);
        grad.addColorStop(0, "rgba(255, 255, 255, 0.55)");
        grad.addColorStop(1, "rgba(255, 255, 255, 0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.ellipse(x, y, rx, ry, (Math.random() - 0.5) * 0.5, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.needsUpdate = true;
    return tex;
  }

  function preloadImageTexture(THREE, url, fallbackUrl, title, accentHex, disposables, timeoutMs = 1200) {
    const loader = new THREE.TextureLoader();
    loader.setCrossOrigin("anonymous");
    const fallbackTex = createFallbackCanvasTexture(THREE, title, accentHex);
    disposables.push(fallbackTex);

    return new Promise((resolve) => {
      let doneFlag = false;
      const finish = (tex) => {
        if (doneFlag) return;
        doneFlag = true;
        resolve(tex);
      };
      loader.load(
        url,
        (tex) => {
          tex.needsUpdate = true;
          disposables.push(tex);
          finish(tex);
        },
        undefined,
        () => {
          if (fallbackUrl) {
            loader.load(
              fallbackUrl,
              (fb) => {
                fb.needsUpdate = true;
                disposables.push(fb);
                finish(fb);
              },
              undefined,
              () => finish(fallbackTex)
            );
          } else {
            finish(fallbackTex);
          }
        }
      );
      window.setTimeout(() => finish(fallbackTex), timeoutMs);
    });
  }

  function preloadAssets(THREE, disposables) {
    const postcardPromises = POSTCARD_DESTINATIONS.map((d) =>
      preloadImageTexture(THREE, d.imageUrl, d.fallbackUrl, d.name, 0x059669, disposables, 1100).then((tex) => ({
        dest: d,
        tex,
      }))
    );
    const earthPromise = preloadImageTexture(
      THREE,
      EARTH_TEXTURE_URL,
      null,
      "Earth",
      0x115e82,
      disposables,
      1100
    ).then((tex) => (tex.image && tex.image.width === 640 ? createGlobeFallbackTexture(THREE) : tex));

    return Promise.all([Promise.all(postcardPromises), earthPromise]);
  }

  function latLonToVec3(THREE, lat, lon, radius) {
    const phi = (90 - lat) * (Math.PI / 180);
    const theta = (lon + 180) * (Math.PI / 180);
    return new THREE.Vector3(
      -(radius * Math.sin(phi) * Math.cos(theta)),
      radius * Math.cos(phi),
      radius * Math.sin(phi) * Math.sin(theta)
    );
  }

  function buildRealisticAirplane(THREE, disposables) {
    const plane = new THREE.Group();
    const creamMat = new THREE.MeshStandardMaterial({ color: 0xfaf6ee, roughness: 0.25, metalness: 0.3 });
    const emeraldMat = new THREE.MeshStandardMaterial({ color: 0x059669, roughness: 0.3, metalness: 0.35 });
    const darkGlassMat = new THREE.MeshStandardMaterial({ color: 0x0f2920, roughness: 0.15, metalness: 0.7 });
    const engineGlowMat = new THREE.MeshBasicMaterial({ color: 0xf97316 });

    // Fuselage
    const bodyGeo = new THREE.CylinderGeometry(0.11, 0.095, 1.35, 16);
    bodyGeo.rotateX(Math.PI / 2);
    const body = new THREE.Mesh(bodyGeo, creamMat);
    plane.add(body);

    // Nose cone
    const noseGeo = new THREE.ConeGeometry(0.11, 0.32, 16);
    noseGeo.rotateX(Math.PI / 2);
    const nose = new THREE.Mesh(noseGeo, creamMat);
    nose.position.z = 0.83;
    plane.add(nose);

    // Cockpit windshield
    const cockpitGeo = new THREE.SphereGeometry(0.095, 12, 10);
    const cockpit = new THREE.Mesh(cockpitGeo, darkGlassMat);
    cockpit.scale.set(0.95, 0.65, 1.25);
    cockpit.position.set(0, 0.055, 0.63);
    plane.add(cockpit);

    // Emerald cabin livery stripe
    const stripeGeo = new THREE.CylinderGeometry(0.113, 0.102, 0.95, 16);
    stripeGeo.rotateX(Math.PI / 2);
    const stripe = new THREE.Mesh(stripeGeo, emeraldMat);
    stripe.position.set(0, -0.005, 0.05);
    plane.add(stripe);

    // Main swept wings
    const wingShape = new THREE.Shape();
    wingShape.moveTo(0, 0.22);
    wingShape.lineTo(1.05, -0.25);
    wingShape.lineTo(1.05, -0.4);
    wingShape.lineTo(0, -0.14);
    wingShape.closePath();
    const wingGeo = new THREE.ExtrudeGeometry(wingShape, { depth: 0.032, bevelEnabled: false });
    wingGeo.rotateX(-Math.PI / 2);

    const rightWing = new THREE.Mesh(wingGeo, creamMat);
    rightWing.position.set(0.05, -0.02, 0.1);
    const leftWing = rightWing.clone();
    leftWing.scale.x = -1;
    leftWing.position.x = -0.05;
    plane.add(rightWing, leftWing);

    // Twin under-wing jet engines
    const engGeo = new THREE.CylinderGeometry(0.048, 0.04, 0.24, 12);
    engGeo.rotateX(Math.PI / 2);
    const intakeGeo = new THREE.RingGeometry(0.02, 0.042, 12);
    [-0.42, 0.42].forEach((x) => {
      const eng = new THREE.Mesh(engGeo, emeraldMat);
      eng.position.set(x, -0.075, 0.08);
      const glow = new THREE.Mesh(intakeGeo, engineGlowMat);
      glow.position.set(x, -0.075, -0.045);
      glow.rotation.y = Math.PI;
      plane.add(eng, glow);
    });

    // Vertical tail fin (Emerald Green) + horizontal tailplane
    const finShape = new THREE.Shape();
    finShape.moveTo(0, 0);
    finShape.lineTo(0, 0.36);
    finShape.lineTo(-0.22, 0.36);
    finShape.lineTo(-0.34, 0);
    finShape.closePath();
    const finGeo = new THREE.ExtrudeGeometry(finShape, { depth: 0.026, bevelEnabled: false });
    finGeo.rotateY(Math.PI / 2);
    const fin = new THREE.Mesh(finGeo, emeraldMat);
    fin.position.set(-0.013, 0.05, -0.42);
    plane.add(fin);

    const hTailGeo = new THREE.BoxGeometry(0.68, 0.022, 0.14);
    const hTail = new THREE.Mesh(hTailGeo, creamMat);
    hTail.position.set(0, 0.04, -0.56);
    plane.add(hTail);

    disposables.push(
      creamMat, emeraldMat, darkGlassMat, engineGlowMat,
      bodyGeo, noseGeo, cockpitGeo, stripeGeo, wingGeo, engGeo, intakeGeo, finGeo, hTailGeo
    );
    return plane;
  }

  function buildCloudField(THREE, disposables) {
    const group = new THREE.Group();
    const cloudMat = new THREE.MeshStandardMaterial({
      color: 0xfaf6ee,
      roughness: 0.92,
      transparent: true,
      opacity: 0.55,
    });
    const puffGeo = new THREE.SphereGeometry(0.42, 14, 12);
    disposables.push(cloudMat, puffGeo);

    const clouds = [];
    for (let i = 0; i < 12; i++) {
      const c = new THREE.Group();
      const puffs = 3 + (i % 3);
      for (let p = 0; p < puffs; p++) {
        const mesh = new THREE.Mesh(puffGeo, cloudMat);
        mesh.position.set((p - 1.2) * 0.44, (p % 2) * 0.16, (Math.random() - 0.5) * 0.25);
        mesh.scale.set(1.15, 0.68, 0.8);
        c.add(mesh);
      }
      c.position.set(
        (Math.random() - 0.5) * 14,
        (Math.random() - 0.5) * 5.2,
        -1.5 - Math.random() * 5.5
      );
      c.userData.speed = 0.45 + Math.random() * 0.65;
      group.add(c);
      clouds.push(c);
    }
    group.userData.clouds = clouds;
    return group;
  }

  function buildPostcardStage(THREE, preloadedPostcards, isNarrow, disposables) {
    const stage = new THREE.Group();
    const orbitGroup = new THREE.Group();
    stage.add(orbitGroup);

    const w = isNarrow ? 1.52 : 2.02;
    const h = isNarrow ? 1.04 : 1.36;
    const ringRadius = isNarrow ? 1.72 : 2.38;

    const borderGeo = new THREE.PlaneGeometry(w + 0.16, h + 0.18);
    const photoGeo = new THREE.PlaneGeometry(w, h);
    const shadowGeo = new THREE.PlaneGeometry(w + 0.28, h + 0.3);
    disposables.push(borderGeo, photoGeo, shadowGeo);

    const postcards = preloadedPostcards.map(({ dest, tex }, idx) => {
      const card = new THREE.Group();
      const targetAngle = (idx / 4) * Math.PI * 2 + Math.PI / 4;
      const targetPos = {
        x: Math.cos(targetAngle) * ringRadius,
        y: Math.sin(targetAngle) * ringRadius * 0.72,
        z: idx % 2 === 0 ? 0.25 : -0.25,
      };

      const shadowMat = new THREE.MeshBasicMaterial({
        color: 0x04110b,
        transparent: true,
        opacity: 0,
        depthWrite: false,
      });
      const shadowMesh = new THREE.Mesh(shadowGeo, shadowMat);
      shadowMesh.position.set(0.08, -0.1, -0.04);

      const borderMat = new THREE.MeshBasicMaterial({
        color: 0xfaf6ee, // Warm Cream postcard frame
        transparent: true,
        opacity: 0,
        side: THREE.DoubleSide,
      });
      const borderMesh = new THREE.Mesh(borderGeo, borderMat);
      borderMesh.position.z = -0.015;

      const photoMat = new THREE.MeshBasicMaterial({
        map: tex,
        transparent: true,
        opacity: 0,
        side: THREE.DoubleSide,
      });
      const photoMesh = new THREE.Mesh(photoGeo, photoMat);
      photoMesh.position.z = 0.01;

      card.add(shadowMesh, borderMesh, photoMesh);
      card.position.set(dest.flyFrom[0], dest.flyFrom[1], dest.flyFrom[2]);
      card.scale.setScalar(0.55);
      card.visible = false;
      orbitGroup.add(card);
      disposables.push(shadowMat, borderMat, photoMat);

      return { dest, card, shadowMat, borderMat, photoMat, targetPos, targetAngle };
    });

    // Glowing flight route circle connecting the 4 destinations in Phase 2
    const routeGeo = new THREE.TorusGeometry(ringRadius * 0.92, 0.022, 12, 96);
    const routeMat = new THREE.MeshBasicMaterial({
      color: 0xf97316,
      transparent: true,
      opacity: 0,
    });
    const routeRing = new THREE.Mesh(routeGeo, routeMat);
    routeRing.scale.y = 0.72;
    orbitGroup.add(routeRing);
    disposables.push(routeGeo, routeMat);

    // Transformation travel particles (Phase 3: postcards -> particles -> 3D Earth)
    const pCount = 900;
    const pStart = new Float32Array(pCount * 3);
    const pTarget = new Float32Array(pCount * 3);
    const pPos = new Float32Array(pCount * 3);
    const pColors = new Float32Array(pCount * 3);
    const palette = [
      new THREE.Color(0x10b981),
      new THREE.Color(0xfaf6ee),
      new THREE.Color(0xf97316),
      new THREE.Color(0x38bdf8),
    ];
    for (let i = 0; i < pCount; i++) {
      const card = postcards[i % 4];
      pStart[i * 3] = card.targetPos.x + (Math.random() - 0.5) * 1.4;
      pStart[i * 3 + 1] = card.targetPos.y + (Math.random() - 0.5) * 1.0;
      pStart[i * 3 + 2] = card.targetPos.z + (Math.random() - 0.5) * 0.6;
      pPos[i * 3] = pStart[i * 3];
      pPos[i * 3 + 1] = pStart[i * 3 + 1];
      pPos[i * 3 + 2] = pStart[i * 3 + 2];

      const phi = Math.acos(2 * Math.random() - 1);
      const theta = Math.random() * Math.PI * 2;
      const r = 1.65;
      pTarget[i * 3] = Math.sin(phi) * Math.cos(theta) * r;
      pTarget[i * 3 + 1] = Math.cos(phi) * r;
      pTarget[i * 3 + 2] = Math.sin(phi) * Math.sin(theta) * r;

      const c = palette[i % palette.length];
      pColors[i * 3] = c.r;
      pColors[i * 3 + 1] = c.g;
      pColors[i * 3 + 2] = c.b;
    }
    const pGeo = new THREE.BufferGeometry();
    pGeo.setAttribute("position", new THREE.BufferAttribute(pPos, 3));
    pGeo.setAttribute("color", new THREE.BufferAttribute(pColors, 3));
    const pMat = new THREE.PointsMaterial({
      size: 0.085,
      vertexColors: true,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const transformParticles = new THREE.Points(pGeo, pMat);
    transformParticles.visible = false;
    stage.add(transformParticles);
    disposables.push(pGeo, pMat);

    return {
      stage,
      orbitGroup,
      postcards,
      routeRing,
      routeMat,
      transformParticles,
      pGeo,
      pMat,
      pStart,
      pTarget,
      pCount,
    };
  }

  function buildTravelGlobe(THREE, earthTex, disposables) {
    const universe = new THREE.Group();
    const globeRadius = 1.68;

    const globeMat = new THREE.MeshStandardMaterial({
      map: earthTex,
      roughness: 0.58,
      metalness: 0.1,
    });
    const sphereGeo = new THREE.SphereGeometry(globeRadius, 48, 36);
    const globeMesh = new THREE.Mesh(sphereGeo, globeMat);
    universe.add(globeMesh);
    disposables.push(sphereGeo, globeMat);

    // Atmospheric cloud sphere rotating gently above Earth's oceans & continents
    const cloudTex = createEarthCloudTexture(THREE);
    const cloudGeo = new THREE.SphereGeometry(globeRadius * 1.028, 36, 28);
    const cloudMat = new THREE.MeshStandardMaterial({
      map: cloudTex,
      transparent: true,
      opacity: 0.58,
      depthWrite: false,
    });
    const earthClouds = new THREE.Mesh(cloudGeo, cloudMat);
    universe.add(earthClouds);
    disposables.push(cloudTex, cloudGeo, cloudMat);

    // Atmospheric halo
    const atmoGeo = new THREE.SphereGeometry(globeRadius * 1.12, 36, 28);
    const atmoMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.16,
      side: THREE.BackSide,
    });
    const atmoMesh = new THREE.Mesh(atmoGeo, atmoMat);
    universe.add(atmoMesh);
    disposables.push(atmoGeo, atmoMat);

    // Illuminated geographical destination markers + pulsing rings
    const markerGeo = new THREE.SphereGeometry(0.052, 12, 12);
    const markerMat = new THREE.MeshBasicMaterial({ color: 0xf97316 });
    const ringGeo = new THREE.RingGeometry(0.075, 0.115, 24);
    const ringMat = new THREE.MeshBasicMaterial({
      color: 0x10b981,
      transparent: true,
      opacity: 0.85,
      side: THREE.DoubleSide,
    });
    disposables.push(markerGeo, markerMat, ringGeo, ringMat);

    const pulseRings = [];
    ALL_DESTINATIONS.forEach((d, idx) => {
      const pos = latLonToVec3(THREE, d.lat, d.lon, globeRadius * 1.025);
      const pin = new THREE.Mesh(markerGeo, markerMat);
      pin.position.copy(pos);
      globeMesh.add(pin);

      const pulse = new THREE.Mesh(ringGeo, ringMat);
      pulse.position.copy(pos);
      pulse.lookAt(pos.clone().multiplyScalar(2));
      pulse.userData.phase = idx * 0.7;
      globeMesh.add(pulse);
      pulseRings.push(pulse);
    });

    // Intercontinental glowing flight paths between destinations
    const routePairs = [
      [0, 2], [2, 4], [4, 7], [7, 1], [1, 5], [5, 6], [0, 3],
    ];
    const flightArcs = [];
    routePairs.forEach(([aIdx, bIdx], idx) => {
      const a = latLonToVec3(THREE, ALL_DESTINATIONS[aIdx].lat, ALL_DESTINATIONS[aIdx].lon, globeRadius * 1.02);
      const b = latLonToVec3(THREE, ALL_DESTINATIONS[bIdx].lat, ALL_DESTINATIONS[bIdx].lon, globeRadius * 1.02);
      const mid = a.clone().add(b).multiplyScalar(0.5).normalize().multiplyScalar(globeRadius * 1.38);
      const curve = new THREE.QuadraticBezierCurve3(a, mid, b);
      const points = curve.getPoints(48);
      const lineGeo = new THREE.BufferGeometry().setFromPoints(points);
      lineGeo.setDrawRange(0, 0);
      const lineMat = new THREE.LineBasicMaterial({
        color: idx % 2 === 0 ? 0xf97316 : 0x6ee7b7,
        transparent: true,
        opacity: 0.9,
      });
      const arc = new THREE.Line(lineGeo, lineMat);
      globeMesh.add(arc);
      disposables.push(lineGeo, lineMat);
      flightArcs.push({ lineGeo, maxCount: points.length });
    });

    return { universe, globeMesh, earthClouds, atmoMat, pulseRings, flightArcs };
  }

  function buildFloatingExplorePanels(THREE, disposables) {
    const orbitGroup = new THREE.Group();
    const hitMeshes = [];
    const panels = [];
    const loader = new THREE.TextureLoader();
    loader.setCrossOrigin("anonymous");

    const frameGeo = new THREE.PlaneGeometry(1.72, 1.18);
    const photoGeo = new THREE.PlaneGeometry(1.6, 1.06);
    const glowGeo = new THREE.PlaneGeometry(2.0, 1.44);
    disposables.push(frameGeo, photoGeo, glowGeo);

    ALL_DESTINATIONS.forEach((dest, idx) => {
      const cardGroup = new THREE.Group();
      const theme = THEMES.find((t) => t.id === dest.chapter) || THEMES[0];

      const glowMat = new THREE.MeshBasicMaterial({
        color: theme.accentHex,
        transparent: true,
        opacity: 0.22,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const glowMesh = new THREE.Mesh(glowGeo, glowMat);
      glowMesh.position.z = -0.04;

      const frameMat = new THREE.MeshStandardMaterial({
        color: 0xfaf6ee,
        roughness: 0.4,
        metalness: 0.15,
        side: THREE.DoubleSide,
      });
      const frameMesh = new THREE.Mesh(frameGeo, frameMat);
      frameMesh.position.z = -0.015;

      const fallbackTex = createFallbackCanvasTexture(THREE, dest.name, theme.accentHex);
      const photoMat = new THREE.MeshBasicMaterial({ map: fallbackTex, side: THREE.DoubleSide });
      disposables.push(fallbackTex);

      const applyTex = (tex) => {
        tex.needsUpdate = true;
        disposables.push(tex);
        photoMat.map = tex;
        photoMat.needsUpdate = true;
      };
      loader.load(dest.imageUrl, applyTex, undefined, () => {
        if (dest.fallbackUrl) loader.load(dest.fallbackUrl, applyTex, undefined, () => {});
      });

      const photoMesh = new THREE.Mesh(photoGeo, photoMat);
      photoMesh.position.z = 0.01;
      photoMesh.userData = { destination: dest, panelIndex: idx };

      cardGroup.add(glowMesh, frameMesh, photoMesh);
      orbitGroup.add(cardGroup);
      hitMeshes.push(photoMesh);
      disposables.push(glowMat, frameMat, photoMat);

      panels.push({
        dest,
        group: cardGroup,
        glowMat,
        currentScale: 1,
        baseAngle: dest.orbitAngle,
        radius: dest.orbitRadius,
        baseY: dest.orbitY,
        phase: idx * 0.85,
      });
    });

    return { orbitGroup, hitMeshes, panels };
  }

  function setOverlayText(kicker, title, subtitle, visible) {
    const box = document.getElementById("intro-caption");
    const kickerEl = document.getElementById("intro-kicker");
    const titleEl = document.getElementById("intro-title");
    const subEl = document.getElementById("intro-subtitle");
    if (!box || !kickerEl || !titleEl || !subEl) return;

    kickerEl.textContent = kicker;
    titleEl.textContent = title;
    subEl.textContent = subtitle;
    box.classList.toggle("is-visible", Boolean(visible));
  }

  function updateStepDots(activeIdx, phase) {
    const dots = document.querySelectorAll(".intro-dot");
    dots.forEach((dot, idx) => {
      dot.classList.remove("is-active", "is-done");
      if (idx < activeIdx) dot.classList.add("is-done");
      else if (idx === activeIdx && phase === "scene") dot.classList.add("is-active");
    });
  }

  function finishIntro() {
    const overlay = document.getElementById("intro-overlay");
    const appShell = document.getElementById("main-app");
    const preview = document.getElementById("intro-dest-preview");
    const finalReveal = document.getElementById("intro-final-reveal");
    const hoverPill = document.getElementById("intro-hover-pill");
    if (preview) preview.hidden = true;
    if (finalReveal) finalReveal.hidden = true;
    if (hoverPill) hoverPill.hidden = true;
    if (activeCleanup) {
      activeCleanup();
      activeCleanup = null;
    }
    if (appShell) appShell.classList.add("is-ready");
    if (overlay) {
      overlay.classList.add("is-exiting");
      window.setTimeout(() => {
        overlay.style.display = "none";
      }, 550);
    }
  }

  function startLayaIntro() {
    const overlay = document.getElementById("intro-overlay");
    const container = document.getElementById("intro-canvas-wrap");
    const appShell = document.getElementById("main-app");
    const exploreBtn = document.getElementById("explore-intro-btn");
    const hoverPill = document.getElementById("intro-hover-pill");
    const hoverCat = document.getElementById("intro-hover-cat");
    const hoverName = document.getElementById("intro-hover-name");
    const previewModal = document.getElementById("intro-dest-preview");
    const previewImg = document.getElementById("intro-preview-img");
    const previewCat = document.getElementById("intro-preview-cat");
    const previewTitle = document.getElementById("intro-preview-title");
    const previewDesc = document.getElementById("intro-preview-desc");
    const previewTags = document.getElementById("intro-preview-tags");
    const previewClose = document.getElementById("intro-preview-close");
    const previewContinue = document.getElementById("intro-preview-continue");
    const previewPlan = document.getElementById("intro-preview-plan");
    const finalReveal = document.getElementById("intro-final-reveal");
    const finalImg = document.getElementById("intro-final-img");
    const finalCta = document.getElementById("intro-final-cta");
    const finalExplore = document.getElementById("intro-final-explore");

    if (!overlay || !container || typeof window.THREE === "undefined") {
      if (appShell) appShell.classList.add("is-ready");
      if (overlay) overlay.style.display = "none";
      return;
    }

    if (activeCleanup) {
      activeCleanup();
      activeCleanup = null;
    }

    overlay.style.display = "flex";
    overlay.style.opacity = "1";
    overlay.classList.remove("is-exiting");
    if (previewModal) previewModal.hidden = true;
    if (finalReveal) finalReveal.hidden = true;
    if (hoverPill) hoverPill.hidden = true;
    if (appShell) appShell.classList.remove("is-ready");

    const THREE = window.THREE;
    const gsapRef = window.gsap || null;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: "high-performance" });
    } catch (_err) {
      finishIntro();
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(window.innerWidth, window.innerHeight);
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const disposables = [];
    let cancelled = false;
    const isNarrow = window.innerWidth < 760;

    preloadAssets(THREE, disposables).then(([preloadedPostcards, earthTex]) => {
      if (cancelled) return;
      launchCinematic(preloadedPostcards, earthTex);
    });

    activeCleanup = () => {
      cancelled = true;
      disposables.forEach((item) => {
        if (item && typeof item.dispose === "function") item.dispose();
      });
      renderer.dispose();
    };

    function launchCinematic(preloadedPostcards, earthTex) {
      const scene = new THREE.Scene();
      scene.background = new THREE.Color(0x0c281d);
      scene.fog = new THREE.FogExp2(0x0c281d, 0.032);

      const baseZ = isNarrow ? 10.6 : 8.2;
      const camera = new THREE.PerspectiveCamera(52, window.innerWidth / window.innerHeight, 0.1, 100);
      camera.position.set(0, 0.25, baseZ);

      const hemiLight = new THREE.HemisphereLight(0xfaf6ee, 0x0b291d, 1.05);
      const sunLight = new THREE.DirectionalLight(0xfff6e5, 1.4);
      sunLight.position.set(5, 6, 7);
      const emeraldLight = new THREE.PointLight(0x10b981, 1.4, 35);
      emeraldLight.position.set(-6, -2, 4);
      const warmLight = new THREE.PointLight(0xf97316, 1.1, 35);
      warmLight.position.set(6, 2, -3);
      scene.add(hemiLight, sunLight, emeraldLight, warmLight);

      const postcardRig = buildPostcardStage(THREE, preloadedPostcards, isNarrow, disposables);
      const airplane = buildRealisticAirplane(THREE, disposables);
      airplane.visible = false;
      airplane.scale.setScalar(0.01);
      const clouds = buildCloudField(THREE, disposables);
      const globeSystem = buildTravelGlobe(THREE, earthTex, disposables);
      const explorePanels = buildFloatingExplorePanels(THREE, disposables);
      globeSystem.universe.add(explorePanels.orbitGroup);
      explorePanels.orbitGroup.visible = false;
      globeSystem.universe.visible = false;
      globeSystem.universe.scale.setScalar(0.25);

      scene.add(clouds, postcardRig.stage, globeSystem.universe, airplane);

      let mode = "cinematic"; // 'cinematic' | 'explore'
      let selectedDest = null;
      let hoveredIndex = -1;
      let activeChapterIdx = 0;
      let rafId = 0;
      const pointerNdc = new THREE.Vector2(-99, -99);
      const parallaxTarget = { x: 0, y: 0 };
      const parallaxCurrent = { x: 0, y: 0 };
      const raycaster = new THREE.Raycaster();

      // Shared animated state controlled smoothly by GSAP
      const animState = {
        phase: 1,
        transformProgress: 0,
        arcDraw: 0,
        planeOrbitProgress: 0,
        planeOrbitRadius: 2.35,
        planeVisible: 0,
        camZ: baseZ,
        camY: 0.25,
      };

      function showExploreMode(chapterIdx = 0) {
        mode = "explore";
        if (masterTl) masterTl.pause();
        if (finalReveal) finalReveal.hidden = true;
        postcardRig.stage.visible = false;
        globeSystem.universe.visible = true;
        globeSystem.universe.scale.setScalar(1);
        explorePanels.orbitGroup.visible = true;
        airplane.visible = true;
        airplane.scale.setScalar(0.75);
        animState.arcDraw = 1;
        activeChapterIdx = chapterIdx;
        const theme = THEMES[chapterIdx] || THEMES[0];
        setOverlayText(`${theme.index} / 04`, theme.title, theme.subtitle, true);
        updateStepDots(chapterIdx, "scene");
        if (exploreBtn) {
          exploreBtn.setAttribute("aria-pressed", "true");
          exploreBtn.textContent = "Replay 4s Intro";
        }
      }

      function revealFinalDestination() {
        if (!finalReveal) return;
        if (finalImg) {
          finalImg.onerror = () => {
            if (finalImg.src !== "/static/assets/hero-travel.jpg") {
              finalImg.src = "/static/assets/hero-travel.jpg";
            }
          };
        }
        finalReveal.hidden = false;
        setOverlayText("", "", "", false);

        if (gsapRef) {
          gsapRef.fromTo(
            finalReveal,
            { opacity: 0 },
            { opacity: 1, duration: 0.55, ease: "power2.out" }
          );
          if (finalImg) {
            gsapRef.fromTo(
              finalImg,
              { scale: 1.1 },
              { scale: 1.0, duration: 1.0, ease: "power2.out" }
            );
          }
          gsapRef.fromTo(
            ".js-reveal-stagger",
            { y: 22, opacity: 0 },
            { y: 0, opacity: 1, duration: 0.55, stagger: 0.1, ease: "power3.out", delay: 0.08 }
          );
          if (finalCta) {
            gsapRef.fromTo(
              finalCta,
              { scale: 0.92, opacity: 0 },
              { scale: 1, opacity: 1, duration: 0.45, ease: "back.out(1.6)", delay: 0.42 }
            );
          }
        }
      }

      // Build continuous 4.00-second synchronized GSAP master timeline
      let masterTl = null;
      if (gsapRef) {
        masterTl = gsapRef.timeline({ defaults: { ease: "power2.out" } });

        // PHASE 1: TRAVEL POSTCARDS (0.00s - 1.00s)
        masterTl.call(() => {
          animState.phase = 1;
          setOverlayText("AROUND THE WORLD", "Your Journey Awaits", "Mountains · Beaches · Streets · Waterfalls", true);
          updateStepDots(0, "scene");
        }, null, 0);

        postcardRig.postcards.forEach((p, idx) => {
          const at = idx * 0.25;
          masterTl.call(() => {
            p.card.visible = true;
          }, null, at);
          masterTl.to(p.card.position, {
            x: p.targetPos.x,
            y: p.targetPos.y,
            z: p.targetPos.z,
            duration: 0.42,
            ease: "power3.out",
          }, at);
          masterTl.to(p.card.scale, { x: 1, y: 1, z: 1, duration: 0.42, ease: "back.out(1.4)" }, at);
          masterTl.to([p.photoMat, p.borderMat], { opacity: 1, duration: 0.28 }, at);
          masterTl.to(p.shadowMat, { opacity: 0.45, duration: 0.28 }, at);
        });

        // PHASE 2: THE JOURNEY BEGINS (1.00s - 1.50s)
        masterTl.call(() => {
          animState.phase = 2;
          airplane.visible = true;
          setOverlayText("THE JOURNEY BEGINS", "Connecting Destinations", "Charting your route across continents", true);
          updateStepDots(1, "scene");
        }, null, 1.0);
        masterTl.to(airplane.scale, { x: 0.92, y: 0.92, z: 0.92, duration: 0.35, ease: "back.out(1.5)" }, 1.0);
        masterTl.to(postcardRig.routeMat, { opacity: 0.85, duration: 0.28 }, 1.05);
        masterTl.to(postcardRig.orbitGroup.rotation, { z: 1.45, y: 0.32, duration: 0.5, ease: "power2.inOut" }, 1.0);

        // PHASE 3: TRANSFORMATION (1.50s - 2.00s)
        masterTl.call(() => {
          animState.phase = 3;
          postcardRig.transformParticles.visible = true;
          globeSystem.universe.visible = true;
          setOverlayText("EXPLORE EARTH", "Your World Connected", "Real-time destinations & flight paths", true);
          updateStepDots(2, "scene");
        }, null, 1.5);

        postcardRig.postcards.forEach((p) => {
          masterTl.to(p.card.position, { x: 0, y: 0, z: 0, duration: 0.35, ease: "power3.in" }, 1.5);
          masterTl.to(p.card.scale, { x: 0.05, y: 0.05, z: 0.05, duration: 0.35, ease: "power2.in" }, 1.5);
          masterTl.to([p.photoMat, p.borderMat, p.shadowMat], { opacity: 0, duration: 0.28 }, 1.55);
        });
        masterTl.to(postcardRig.routeMat, { opacity: 0, duration: 0.25 }, 1.55);
        masterTl.to(postcardRig.pMat, { opacity: 0.95, duration: 0.16 }, 1.52);
        masterTl.to(animState, { transformProgress: 1, duration: 0.44, ease: "power2.inOut" }, 1.54);
        masterTl.to(postcardRig.pMat, { opacity: 0, duration: 0.22 }, 1.82);
        masterTl.to(globeSystem.universe.scale, { x: 1, y: 1, z: 1, duration: 0.42, ease: "power3.out" }, 1.62);
        masterTl.to(airplane.scale, { x: 0.65, y: 0.65, z: 0.65, duration: 0.35 }, 1.65);

        // PHASE 4: WORLD EXPLORATION (2.00s - 3.00s)
        masterTl.call(() => {
          animState.phase = 4;
          postcardRig.stage.visible = false;
          setOverlayText("GLOBAL DISCOVERY", "Around the World", "Illuminating routes, weather & stays", true);
          updateStepDots(3, "scene");
        }, null, 2.0);
        masterTl.to(animState, {
          camZ: isNarrow ? 7.2 : 5.2,
          camY: 0.38,
          arcDraw: 1,
          planeOrbitProgress: 1,
          duration: 1.0,
          ease: "power2.inOut",
        }, 2.0);

        // PHASE 5: DESTINATION REVEAL (3.00s - 4.00s)
        masterTl.call(() => {
          animState.phase = 5;
          revealFinalDestination();
        }, null, 3.0);
        masterTl.to(animState, { camZ: 2.8, duration: 0.8, ease: "power2.in" }, 3.0);
      } else {
        // Fallback if GSAP ever fails to load
        showExploreMode(0);
      }

      function openDestinationPreview(dest) {
        if (!dest || !previewModal) return;
        selectedDest = dest;
        if (previewImg) {
          previewImg.src = dest.imageUrl;
          previewImg.alt = `${dest.name}, ${dest.country}`;
          previewImg.onerror = () => {
            if (dest.fallbackUrl && previewImg.src !== dest.fallbackUrl) previewImg.src = dest.fallbackUrl;
          };
        }
        if (previewCat) previewCat.textContent = `${dest.category.toUpperCase()} · ${dest.country.toUpperCase()}`;
        if (previewTitle) previewTitle.textContent = `${dest.name}, ${dest.country}`;
        if (previewDesc) previewDesc.textContent = dest.desc;
        if (previewTags) {
          previewTags.innerHTML = (dest.tags || [])
            .map((tag) => `<span class="intro-preview-tag">${tag}</span>`)
            .join("");
        }
        previewModal.hidden = false;
      }

      function closeDestinationPreview() {
        if (previewModal) previewModal.hidden = true;
        selectedDest = null;
      }

      function onPointerMove(e) {
        const rect = renderer.domElement.getBoundingClientRect();
        const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
        const ny = -(((e.clientY - rect.top) / rect.height) * 2 - 1);
        pointerNdc.set(nx, ny);
        parallaxTarget.x = nx * 0.42;
        parallaxTarget.y = ny * 0.25;
      }

      function onCanvasClick() {
        if (mode === "explore" && hoveredIndex >= 0 && explorePanels.panels[hoveredIndex]) {
          openDestinationPreview(explorePanels.panels[hoveredIndex].dest);
        }
      }

      function onExploreClick() {
        if (mode === "explore") {
          startLayaIntro();
        } else {
          showExploreMode(0);
        }
      }

      function onDotClick(e) {
        const idx = Number(e.currentTarget.dataset.chapter || 0);
        showExploreMode(idx);
      }

      function onPlanClick() {
        const dest = selectedDest;
        closeDestinationPreview();
        finishIntro();
        if (dest && typeof window.LayaSelectDestinationFromIntro === "function") {
          window.LayaSelectDestinationFromIntro(dest.planQuery);
        }
      }

      function onResize() {
        camera.aspect = window.innerWidth / window.innerHeight;
        camera.updateProjectionMatrix();
        renderer.setSize(window.innerWidth, window.innerHeight);
      }

      function onFinalExplore() {
        showExploreMode(0);
      }

      function onFinalCta() {
        finishIntro();
      }

      renderer.domElement.addEventListener("pointermove", onPointerMove);
      renderer.domElement.addEventListener("click", onCanvasClick);
      exploreBtn?.addEventListener("click", onExploreClick);
      finalExplore?.addEventListener("click", onFinalExplore);
      finalCta?.addEventListener("click", onFinalCta);
      previewClose?.addEventListener("click", closeDestinationPreview);
      previewContinue?.addEventListener("click", closeDestinationPreview);
      previewPlan?.addEventListener("click", onPlanClick);
      const dotEls = Array.from(document.querySelectorAll(".intro-dot[data-chapter]"));
      dotEls.forEach((d) => d.addEventListener("click", onDotClick));
      window.addEventListener("resize", onResize);

      const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const motionFactor = reducedMotion ? 0.2 : 1;

      function frame(now) {
        const t = now / 1000;
        parallaxCurrent.x += (parallaxTarget.x - parallaxCurrent.x) * 0.08;
        parallaxCurrent.y += (parallaxTarget.y - parallaxCurrent.y) * 0.08;

        // Drift atmospheric clouds smoothly across all phases
        clouds.userData.clouds.forEach((c) => {
          c.position.x += c.userData.speed * 0.012 * motionFactor;
          if (c.position.x > 8) c.position.x = -8;
        });

        // Update particle morph (Phase 3)
        if (postcardRig.transformParticles.visible) {
          const pAttr = postcardRig.pGeo.attributes.position;
          const k = animState.transformProgress;
          for (let i = 0; i < postcardRig.pCount; i++) {
            const sx = postcardRig.pStart[i * 3];
            const sy = postcardRig.pStart[i * 3 + 1];
            const sz = postcardRig.pStart[i * 3 + 2];
            const tx = postcardRig.pTarget[i * 3];
            const ty = postcardRig.pTarget[i * 3 + 1];
            const tz = postcardRig.pTarget[i * 3 + 2];
            pAttr.setXYZ(i, sx + (tx - sx) * k, sy + (ty - sy) * k, sz + (tz - sz) * k);
          }
          pAttr.needsUpdate = true;
          postcardRig.transformParticles.rotation.y = t * 0.6;
        }

        // Update realistic 3D Earth, clouds, markers, and intercontinental flight arcs
        if (globeSystem.universe.visible) {
          globeSystem.globeMesh.rotation.y += 0.004 * motionFactor;
          globeSystem.earthClouds.rotation.y += 0.0055 * motionFactor;
          globeSystem.universe.rotation.y = parallaxCurrent.x * 0.25;
          globeSystem.universe.rotation.x = -parallaxCurrent.y * 0.15;

          globeSystem.pulseRings.forEach((ring) => {
            const s = 1 + Math.sin(t * 4 + ring.userData.phase) * 0.32;
            ring.scale.setScalar(s);
          });

          globeSystem.flightArcs.forEach(({ lineGeo, maxCount }) => {
            lineGeo.setDrawRange(0, Math.floor(maxCount * animState.arcDraw));
          });
        }

        // Position airplane (Phase 2 central hover -> Phase 3/4/Explore orbiting Earth)
        if (airplane.visible) {
          if (animState.phase <= 2 && mode === "cinematic") {
            airplane.position.set(0, Math.sin(t * 3) * 0.08, 0.45);
            airplane.rotation.set(0.12, Math.sin(t * 1.5) * 0.15, Math.sin(t * 2) * 0.1);
          } else {
            const orbitA = (mode === "explore" ? t * 0.45 : animState.planeOrbitProgress * Math.PI * 1.65) + 0.5;
            const orbitR = 2.25;
            const px = Math.cos(orbitA) * orbitR;
            const py = Math.sin(orbitA * 1.3) * 0.62;
            const pz = Math.sin(orbitA) * orbitR;
            airplane.position.set(px, py, pz);
            const nextA = orbitA + 0.05;
            airplane.lookAt(
              Math.cos(nextA) * orbitR,
              Math.sin(nextA * 1.3) * 0.62,
              Math.sin(nextA) * orbitR
            );
          }
        }

        // Explore Mode: Orbiting real destination panels + raycast hover zoom
        if (mode === "explore" && explorePanels.orbitGroup.visible) {
          if (!previewModal || previewModal.hidden) {
            raycaster.setFromCamera(pointerNdc, camera);
            const hits = raycaster.intersectObjects(explorePanels.hitMeshes, false);
            const newHover = hits.length > 0 ? hits[0].object.userData.panelIndex : -1;
            if (newHover !== hoveredIndex) {
              hoveredIndex = newHover;
              renderer.domElement.style.cursor = hoveredIndex >= 0 ? "pointer" : "default";
              if (hoverPill && hoverCat && hoverName) {
                if (hoveredIndex >= 0) {
                  const d = explorePanels.panels[hoveredIndex].dest;
                  hoverCat.textContent = d.category.toUpperCase();
                  hoverName.textContent = `${d.name}, ${d.country}`;
                  hoverPill.hidden = false;
                } else {
                  hoverPill.hidden = true;
                }
              }
            }
          }

          const activeChapterId = (THEMES[activeChapterIdx] || THEMES[0]).id;
          const spin = t * 0.14 * motionFactor;
          explorePanels.panels.forEach((p, idx) => {
            const isHovered = idx === hoveredIndex;
            const isMatch = p.dest.chapter === activeChapterId;
            const angle = p.baseAngle + spin;
            const r = p.radius + (isHovered ? 0.42 : isMatch ? 0.2 : 0);
            const bob = Math.sin(t * 1.2 + p.phase) * 0.16 * motionFactor;
            p.group.position.set(Math.cos(angle) * r, p.baseY + bob, Math.sin(angle) * r);
            p.group.lookAt(camera.position.x, camera.position.y * 0.4, camera.position.z + 1.5);

            const targetScale = isHovered ? 1.2 : isMatch ? 1.07 : 0.94;
            p.currentScale += (targetScale - p.currentScale) * 0.12;
            p.group.scale.setScalar(p.currentScale);

            const targetGlow = isHovered ? 0.62 : isMatch ? 0.34 : 0.14;
            p.glowMat.opacity += (targetGlow - p.glowMat.opacity) * 0.12;
          });
        }

        camera.position.x = parallaxCurrent.x * 0.85;
        camera.position.y = (mode === "explore" ? 0.55 : animState.camY) + parallaxCurrent.y * 0.55;
        camera.position.z = mode === "explore" ? (isNarrow ? 10.6 : 8.2) : animState.camZ;
        camera.lookAt(0, 0, 0);

        renderer.render(scene, camera);
        rafId = requestAnimationFrame(frame);
      }

      rafId = requestAnimationFrame(frame);

      activeCleanup = () => {
        cancelAnimationFrame(rafId);
        if (masterTl) masterTl.kill();
        renderer.domElement.removeEventListener("pointermove", onPointerMove);
        renderer.domElement.removeEventListener("click", onCanvasClick);
        exploreBtn?.removeEventListener("click", onExploreClick);
        finalExplore?.removeEventListener("click", onFinalExplore);
        finalCta?.removeEventListener("click", onFinalCta);
        previewClose?.removeEventListener("click", closeDestinationPreview);
        previewContinue?.removeEventListener("click", closeDestinationPreview);
        previewPlan?.removeEventListener("click", onPlanClick);
        dotEls.forEach((d) => d.removeEventListener("click", onDotClick));
        window.removeEventListener("resize", onResize);
        disposables.forEach((item) => {
          if (item && typeof item.dispose === "function") item.dispose();
        });
        renderer.dispose();
      };
    }
  }

  window.LayaIntro = {
    start: startLayaIntro,
    skip: finishIntro,
  };
})();
