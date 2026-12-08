/**
 * Laya Editorial Motion Engine (GSAP + IntersectionObserver + Pointer Physics)
 * Orchestrates:
 *   - Hero text mask clip-path entrance & controlled scroll parallax
 *   - Scroll storytelling backdrop crossfading across narrative chapters
 *   - Asymmetric gallery & section clip-mask reveals
 *   - Magnetic CTA buttons & subtle editorial cursor ring
 *   - Adaptive transparent/ivory navigation bar polarity
 */
(function () {
  const prefersReducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function initCustomCursor() {
    if (!window.matchMedia("(pointer: fine)").matches || prefersReducedMotion()) return;
    const dot = document.createElement("div");
    dot.className = "editorial-cursor";
    dot.setAttribute("aria-hidden", "true");
    document.body.appendChild(dot);

    let tx = -100;
    let ty = -100;
    let cx = -100;
    let cy = -100;

    window.addEventListener(
      "pointermove",
      (e) => {
        tx = e.clientX;
        ty = e.clientY;
        dot.classList.add("is-visible");
        const interactive = e.target.closest("button, a, .dest-card, .globe-dest-btn, input, select, textarea");
        const photoCard = e.target.closest(".dest-card");
        dot.classList.toggle("is-hovering", Boolean(interactive));
        dot.classList.toggle("is-photo", Boolean(photoCard));
      },
      { passive: true }
    );
    document.addEventListener("mouseleave", () => dot.classList.remove("is-visible"));

    const tick = () => {
      cx += (tx - cx) * 0.22;
      cy += (ty - cy) * 0.22;
      dot.style.transform = `translate3d(${cx}px, ${cy}px, 0)`;
      window.requestAnimationFrame(tick);
    };
    window.requestAnimationFrame(tick);
  }

  function initMagneticButtons() {
    if (!window.matchMedia("(pointer: fine)").matches || prefersReducedMotion()) return;
    document.querySelectorAll("[data-magnetic], .btn-hero-primary, .btn-ai-generate").forEach((btn) => {
      btn.addEventListener("pointermove", (e) => {
        const rect = btn.getBoundingClientRect();
        const x = (e.clientX - rect.left - rect.width / 2) * 0.16;
        const y = (e.clientY - rect.top - rect.height / 2) * 0.22;
        if (window.gsap) {
          window.gsap.to(btn, { x, y, duration: 0.35, ease: "power3.out" });
        } else {
          btn.style.transform = `translate(${x}px, ${y}px)`;
        }
      });
      btn.addEventListener("pointerleave", () => {
        if (window.gsap) {
          window.gsap.to(btn, { x: 0, y: 0, duration: 0.5, ease: "elastic.out(1, 0.5)" });
        } else {
          btn.style.transform = "";
        }
      });
    });
  }

  function initHeroEntrance() {
    if (prefersReducedMotion() || !window.gsap) return;
    const gsap = window.gsap;
    const img = document.querySelector(".travel-hero .hero-bg-img");
    if (img) {
      gsap.fromTo(img, { scale: 1.12 }, { scale: 1.02, duration: 1.8, ease: "power3.out" });
    }
    const items = document.querySelectorAll(".hero-clip-reveal");
    if (items.length) {
      gsap.fromTo(
        items,
        { yPercent: 28, opacity: 0, clipPath: "inset(0 0 100% 0)" },
        { yPercent: 0, opacity: 1, clipPath: "inset(0 0 0% 0)", duration: 1.05, stagger: 0.11, ease: "power3.out", delay: 0.12 }
      );
    }
  }

  function initScrollChoreography() {
    const navbar = document.querySelector(".navbar");
    const hero = document.querySelector(".travel-hero");
    const heroImg = hero?.querySelector(".hero-bg-img");
    const storySection = document.querySelector("#editorial-scroll-story");
    const bgSlides = document.querySelectorAll(".story-bg-slide");
    const storyChapters = document.querySelectorAll(".story-chapter-item");

    const updateOnScroll = () => {
      const sy = window.scrollY;
      if (navbar) {
        const heroBottom = hero ? hero.getBoundingClientRect().bottom : 0;
        const mainApp = document.getElementById("main-app");
        const isTool = mainApp?.classList.contains("tool-active");
        const overDarkHero = !isTool && heroBottom > 72;
        navbar.classList.toggle("is-scrolled", sy > 24);
        navbar.classList.toggle("is-over-light", !overDarkHero);
      }

      if (!prefersReducedMotion() && hero && heroImg) {
        const rect = hero.getBoundingClientRect();
        if (rect.bottom > 0) {
          const progress = Math.min(1, Math.max(0, -rect.top / Math.max(1, rect.height)));
          heroImg.style.transform = `scale(${(1.02 + progress * 0.08).toFixed(4)}) translateY(${(progress * 42).toFixed(1)}px)`;
        }
      }

      if (storySection && storyChapters.length && bgSlides.length) {
        let activeChapter = 0;
        const mid = window.innerHeight * 0.52;
        storyChapters.forEach((ch, idx) => {
          const r = ch.getBoundingClientRect();
          if (r.top <= mid) activeChapter = idx;
          ch.classList.toggle("is-active", idx === activeChapter);
        });
        bgSlides.forEach((slide, idx) => {
          slide.classList.toggle("is-active", idx === activeChapter);
        });
      }
    };

    window.addEventListener("scroll", updateOnScroll, { passive: true });
    updateOnScroll();

    // Editorial mask clip-path reveals for sections and gallery photographs
    const targets = document.querySelectorAll(".editorial-reveal, .dest-card");
    if (!("IntersectionObserver" in window) || prefersReducedMotion()) {
      targets.forEach((el) => el.classList.add("is-revealed"));
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-revealed");
            io.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.14, rootMargin: "0px 0px -40px 0px" }
    );
    targets.forEach((el) => io.observe(el));

    // Horizontal filmstrip wheel-to-horizontal convenience
    const filmstrip = document.querySelector(".editorial-filmstrip-track");
    if (filmstrip) {
      filmstrip.addEventListener(
        "wheel",
        (ev) => {
          if (Math.abs(ev.deltaY) > Math.abs(ev.deltaX)) {
            const atStart = filmstrip.scrollLeft <= 0 && ev.deltaY < 0;
            const atEnd = filmstrip.scrollLeft + filmstrip.clientWidth >= filmstrip.scrollWidth - 2 && ev.deltaY > 0;
            if (!atStart && !atEnd) {
              ev.preventDefault();
              filmstrip.scrollLeft += ev.deltaY * 1.15;
            }
          }
        },
        { passive: false }
      );
    }
  }

  function initAll() {
    initCustomCursor();
    initMagneticButtons();
    initScrollChoreography();
  }

  window.LayaEditorialMotion = {
    init: initAll,
    playHeroEntrance: initHeroEntrance,
  };
})();
