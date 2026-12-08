/**
 * Laya Web UI Controller — Auth Gate + Two-Step AI Tourist Guide
 */
(function () {
  const API = window.LayaAPI;

  const CURRENCY_SYMBOLS = {
    USD: "$",
    INR: "₹",
    EUR: "€",
    GBP: "£",
    JPY: "¥",
    AED: "AED ",
    AUD: "A$",
    CAD: "C$",
    SGD: "S$",
    THB: "฿",
    CHF: "CHF ",
    KRW: "₩",
  };

  const QUICK_PLACE_SUGGESTIONS = [
    { aliases: ["begur"], short_name: "Begur", display_name: "Begur, Bengaluru, Karnataka, India", subtitle: "Bengaluru, Karnataka, India", place_type: "Neighborhood" },
    { aliases: ["bengaluru", "bangalore"], short_name: "Bengaluru", display_name: "Bengaluru, Karnataka, India", subtitle: "Karnataka, India", place_type: "City" },
    { aliases: ["belur", "beluru"], short_name: "Belur", display_name: "Belur (Beluru), Karnataka, India", subtitle: "Karnataka, India", place_type: "Town" },
    { aliases: ["belgaum", "belagavi"], short_name: "Belagavi", display_name: "Belagavi (Belgaum), Karnataka, India", subtitle: "Karnataka, India", place_type: "City" },
    { aliases: ["bellary", "ballari"], short_name: "Ballari", display_name: "Ballari (Bellary), Karnataka, India", subtitle: "Karnataka, India", place_type: "City" },
    { aliases: ["berhampur"], short_name: "Berhampur", display_name: "Berhampur, Odisha, India", subtitle: "Odisha, India", place_type: "City" },
    { aliases: ["betul"], short_name: "Betul", display_name: "Betul, Madhya Pradesh, India", subtitle: "Madhya Pradesh, India", place_type: "City" },
  ];

  const state = {
    user: null,
    gender: "neutral",
    currency: localStorage.getItem("tp_currency") || "USD",
    fxRatesFromUsd: { USD: 1.0, INR: 84.5, EUR: 0.92, GBP: 0.79, JPY: 152.0, AED: 3.6725, AUD: 1.54, CAD: 1.4, SGD: 1.34, THB: 34.5, CHF: 0.88, KRW: 1395.0 },
    fxSource: "loading",
    activePage: "guide",
    guideStep: "place", // 'place' | 'details' | 'workspace'
    placeQuery: "",
    selectedGeo: null,
    activeGuide: null,
    displayCurrency: "USD",
    trips: [],
    chatHistory: [],
    voiceEnabled: false,
    recognition: null,
    voiceSessionActive: false,
    voiceProcessing: false,
    voiceTripDraft: {},
    voiceConversation: [],
    speechSequence: 0,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(val) {
    if (val === null || val === undefined) return "";
    return String(val)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function isStandaloneGreeting(message) {
    const normalized = String(message || "").toLocaleLowerCase().replace(/[^a-z]+/g, " ").trim().replace(/\s+/g, " ");
    return /^(?:h+i+|he+y+|h+e+l+l+o+|y+o+|h+o+w+d+y+|s+u+p+|good morning|good afternoon|good evening|namaste|vanakkam|what s up|whats up|how are you)(?:\s+(?:there|laya|guide|assistant|friend|[a-z]{2,20}))?$/.test(normalized);
  }

  function formatGuideMarkdown(text) {
    const escaped = escapeHtml(text || "");
    return escaped
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\n/g, "<br>");
  }

  function showToast(message, isError = false) {
    const toast = $("toast");
    if (!toast) return;
    toast.textContent = message;
    toast.className = `toast is-visible ${isError ? "is-error" : "is-ok"}`;
    window.clearTimeout(showToast._timer);
    showToast._timer = window.setTimeout(() => {
      toast.classList.remove("is-visible");
    }, 3800);
  }

  function setVoiceStatus(message) {
    const status = $("voice-status");
    if (status) status.textContent = message;
  }

  function speakGuideReply(text) {
    if (!text) return false;
    if (state.voiceSessionActive) {
      state.voiceConversation.push({ role: "assistant", content: String(text).replace(/\*\*/g, "") });
      state.voiceConversation = state.voiceConversation.slice(-12);
    }
    const transcript = $("voice-transcript");
    if (state.voiceSessionActive && transcript) {
      transcript.textContent = `${transcript.textContent}\nLaya: ${String(text).replace(/\*\*/g, "")}`.trim();
    }
    if (!state.voiceEnabled || !window.speechSynthesis) {
      state.voiceProcessing = false;
      if (state.voiceSessionActive) window.setTimeout(() => startVoiceInput("assistant"), 350);
      return false;
    }
    const sequence = ++state.speechSequence;
    state.voiceProcessing = true;
    if (state.recognition) state.recognition.stop();
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(String(text).replace(/\*\*/g, ""));
    utterance.lang = $("voice-language")?.value || "en-IN";
    setVoiceStatus("Laya is replying...");
    utterance.onend = () => {
      if (sequence === state.speechSequence && state.voiceSessionActive) {
        state.voiceProcessing = false;
        setVoiceStatus("Listening for your reply...");
        if (!state.recognition) window.setTimeout(() => startVoiceInput("assistant"), 350);
      }
    };
    utterance.onerror = () => {
      if (sequence === state.speechSequence && state.voiceSessionActive) {
        state.voiceProcessing = false;
        if (!state.recognition) window.setTimeout(() => startVoiceInput("assistant"), 500);
      }
    };
    window.speechSynthesis.speak(utterance);
    return true;
  }

  function startVoiceInput(target) {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setVoiceStatus("Voice input is not supported in this browser. Try Chrome or Edge, or type your request.");
      return;
    }
    if (state.recognition || !state.voiceSessionActive) {
      if (state.recognition) setVoiceStatus("Already listening. Finish speaking or wait for the microphone to close.");
      return;
    }
    const recognition = new SpeechRecognition();
    state.recognition = recognition;
    recognition.lang = $("voice-language")?.value || "en-IN";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;
    recognition.onstart = () => {
      setVoiceStatus("Listening. Speak naturally; tap the mic again to end the conversation.");
      $("main-voice-btn")?.classList.add("is-listening");
      const label = $("main-voice-btn")?.querySelector(".main-voice-label");
      if (label) label.textContent = "Listening…";
    };
    recognition.onresult = (event) => {
      let finalText = "";
      let interimText = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const transcript = event.results[i][0]?.transcript || "";
        if (event.results[i].isFinal) finalText += transcript;
        else interimText += transcript;
      }
      const transcriptBox = $("voice-transcript");
      if (transcriptBox && interimText) transcriptBox.textContent = `Hearing: ${interimText}`;
      if (finalText.trim()) {
        const cleaned = finalText.trim();
        if (transcriptBox) transcriptBox.textContent = `You said: “${cleaned}”`;
        state.voiceProcessing = true;
        routeVoiceCommand(cleaned);
      }
    };
    recognition.onerror = (event) => {
      const message = event.error === "not-allowed" ? "Microphone access is blocked. Allow it in your browser settings to use voice." :
        event.error === "no-speech" ? "I didn’t hear anything. I’ll keep the conversation ready; try speaking again." :
        `Voice input stopped (${event.error}). You can retry or use the menu.`;
      setVoiceStatus(message);
      if (["not-allowed", "service-not-allowed"].includes(event.error)) stopVoiceSession();
    };
    recognition.onend = () => {
      state.recognition = null;
      $("main-voice-btn")?.classList.remove("is-listening");
      const label = $("main-voice-btn")?.querySelector(".main-voice-label");
      if (label) label.textContent = state.voiceSessionActive ? "Your turn" : "Tap to talk";
      if (state.voiceSessionActive && !state.voiceProcessing) {
        window.setTimeout(() => startVoiceInput("assistant"), 450);
      }
    };
    try { recognition.start(); }
    catch (_error) {
      state.recognition = null;
      setVoiceStatus("Could not start voice input. Check microphone permission and try again.");
    }
  }

  function stopVoiceSession() {
    state.voiceSessionActive = false;
    state.voiceProcessing = false;
    if (state.recognition) state.recognition.stop();
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    state.speechSequence += 1;
    state.voiceEnabled = false;
    const button = $("main-voice-btn");
    button?.classList.remove("is-listening");
    button?.classList.remove("is-session-active");
    button?.setAttribute("aria-pressed", "false");
    const label = button?.querySelector(".main-voice-label");
    if (label) label.textContent = "Tap to talk";
    setVoiceStatus("Conversation paused. Tap the mic when you are ready.");
  }

  function startVoiceSession() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setVoiceStatus("Voice is not supported in this browser. Use Chrome or Edge, or choose a tool from Menu.");
      return;
    }
    state.voiceSessionActive = true;
    state.voiceEnabled = true;
    $("main-voice-btn")?.setAttribute("aria-pressed", "true");
    $("main-voice-btn")?.classList.add("is-session-active");
    setVoiceStatus("Starting your voice conversation. Your browser will ask for microphone access.");
    startVoiceInput("assistant");
  }

  async function routeVoiceCommand(text) {
    const trimmed = text.trim();
    state.voiceConversation.push({ role: "user", content: trimmed });
    state.voiceConversation = state.voiceConversation.slice(-12);
    if (/^(stop|stop listening|pause|end conversation|goodbye|bye)$/i.test(trimmed)) {
      stopVoiceSession();
      state.voiceEnabled = true;
      speakGuideReply("Okay, conversation paused. Tap the mic when you need me.");
      return;
    }
    if (isStandaloneGreeting(trimmed)) {
      const firstName = state.user?.name?.trim().split(/\s+/)[0];
      const destination = state.activeGuide?.short_destination || state.activeGuide?.trip?.destination;
      const nameGreeting = firstName ? `Hi ${firstName}!` : "Hi!";
      const isWellbeingGreeting = /^how are you\b/i.test(trimmed);
      const reply = isWellbeingGreeting
        ? `I'm doing well, thanks for asking, ${firstName || "friend"}. How can I help${destination ? ` with your trip to ${destination}` : ""}?`
        : `${nameGreeting} I'm here and ready to help${destination ? ` with your trip to ${destination}` : ""}. What would you like to know?`;
      speakGuideReply(reply);
      return;
    }
    try {
      setVoiceStatus("Understanding your request with the local AI model...");
      if (typeof API.interpretVoiceCommand !== "function") {
        throw new Error("Laya scripts are out of date. Refresh the page with Ctrl+F5 and try again.");
      }
      const today = new Date();
      const localToday = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
      const result = await API.interpretVoiceCommand(trimmed, {
        page: state.activePage,
        guide_step: state.guideStep,
        today: localToday,
        destination: state.activeGuide?.trip?.destination || state.placeQuery || null,
        trip: state.activeGuide?.trip || null,
        trip_draft: state.voiceTripDraft || {},
        active_guide: state.activeGuide ? {
          destination: state.activeGuide.resolved_destination || state.activeGuide.short_destination || null,
          day_plan: (state.activeGuide.days_guide || []).slice(0, 7).map((day) => ({
            day: day.day_number,
            headline: day.headline,
            stops: (day.stops || []).slice(0, 5).map((stop) => stop.title),
          })),
          hotel_options: (state.activeGuide.hotels || []).slice(0, 4).map((hotel) => hotel.name),
          weather: (state.activeGuide.weather?.days || []).slice(0, 3).map((day) => day.weather_summary),
        } : null,
        fare_search: {
          origin: $("fare-origin")?.value || null,
          destination: $("fare-destination")?.value || null,
          travel_date: $("fare-date")?.value || null,
          mode: $("fare-mode")?.value || null,
        },
        recent_conversation: state.voiceConversation.slice(-4),
      });
      const intent = result.intent || {};
      const reply = String(intent.reply || "I heard you. Tell me a little more so I can help.");
      if (intent.action === "clarify" && (intent.origin || intent.mode || /\b(fare|flight|bus|train)\b/i.test(trimmed))) {
        intent.action = "fare_search";
      }
      if (intent.action === "clarify" && !state.activeGuide && state.guideStep === "details" &&
          (intent.start_date || intent.end_date || intent.duration_days || intent.budget || intent.travellers || Object.keys(state.voiceTripDraft || {}).length > 0)) {
        intent.action = "plan_trip";
      }
      if (intent.action === "greeting" || intent.action === "clarify") {
        speakGuideReply(reply);
        return;
      }
      if (intent.action === "open_page") {
        const page = intent.page || "guide";
        setPage(page);
        if (page === "guide" && state.activeGuide) $("page-guide")?.classList.remove("voice-home");
        else if (page === "guide") $("page-guide")?.classList.add("voice-home");
        speakGuideReply(reply);
        return;
      }
      if (intent.action === "plan_trip") {
        if (state.activeGuide?.trip?.trip_id) {
          const asksForNewTrip = /\b(new|another|different)\s+(?:trip|journey|vacation|holiday)\b/i.test(trimmed) &&
            intent.destination && intent.destination.toLowerCase() !== String(state.activeGuide.trip.destination || "").toLowerCase();
          if (asksForNewTrip) {
            state.activeGuide = null;
            state.voiceTripDraft = {};
            state.placeQuery = "";
            setGuideStep("place");
            $("page-guide")?.classList.add("voice-home");
          } else {
            const changed = await updateVoiceTrip(intent);
            if (!changed) await sendChatMessage(trimmed);
            return;
          }
        }
        state.voiceTripDraft = { ...(state.voiceTripDraft || {}), ...intent };
        if (intent.destination) state.placeQuery = intent.destination;
        if (state.placeQuery) {
          const input = $("place-blank-input");
          if (input) input.value = state.placeQuery;
          setGuideStep("details");
          $("page-guide")?.classList.remove("voice-home");
        }
        const draft = state.voiceTripDraft;
        if (draft.duration_days && !draft.start_date) {
          const start = new Date(`${localToday}T12:00:00`);
          start.setDate(start.getDate() + 7);
          draft.start_date = start.toISOString().slice(0, 10);
        }
        if (draft.duration_days && draft.start_date && !draft.end_date) {
          const end = new Date(`${draft.start_date}T12:00:00`);
          end.setDate(end.getDate() + Math.max(1, Number(draft.duration_days)) - 1);
          draft.end_date = end.toISOString().slice(0, 10);
        }
        if (draft.start_date) $("plan-start-date").value = draft.start_date;
        if (draft.end_date) $("plan-end-date").value = draft.end_date;
        if (draft.budget) $("plan-budget").value = String(draft.budget);
        if (draft.currency) $("plan-currency").value = String(draft.currency).toUpperCase();
        if (draft.travellers) $("plan-travellers").value = String(draft.travellers);
        if (draft.travelling_with) {
          $("plan-companions").value = String(draft.travelling_with).toLowerCase();
          syncCompanionPills(draft.travelling_with);
        }
        updateFxPreview();
        const missing = [];
        if (!state.placeQuery) missing.push("destination");
        if (!draft.start_date || !draft.end_date) missing.push("dates or trip duration");
        if (!draft.budget) missing.push("total budget");
        if (!draft.travellers) missing.push("number of travelers");
        if (!draft.travelling_with) missing.push("who is traveling with you");
        if (missing.length) {
          speakGuideReply(reply || `I still need your ${missing.join(", ")}.`);
          return;
        }
        await submitVoiceTripPlan();
        return;
      }
      if (intent.action === "fare_search") {
        setPage("fares");
        if (intent.origin) $("fare-origin").value = intent.origin;
        if (intent.destination) $("fare-destination").value = intent.destination;
        if (intent.start_date) $("fare-date").value = intent.start_date;
        if (intent.mode) $("fare-mode").value = intent.mode;
        const missing = [];
        if (!$("fare-origin").value.trim()) missing.push("origin");
        if (!$("fare-destination").value.trim()) missing.push("destination");
        if (!$("fare-date").value) missing.push("travel date");
        if (missing.length) { speakGuideReply(reply || `For a fare search, I need your ${missing.join(" and ")}.`); return; }
        $("fare-search-form").requestSubmit();
        return;
      }
      if (["hotel_search", "restaurant_search", "places_search", "weather"].includes(intent.action)) {
        await runVoiceDiscovery(intent);
        return;
      }
      if (intent.action === "guide_chat" && state.activeGuide) {
        appendChatMessage("user", trimmed);
        appendChatMessage("guide", reply);
        return;
      }
      speakGuideReply(reply);
    } catch (error) {
      setVoiceStatus(error.message);
      state.voiceProcessing = false;
      if (window.speechSynthesis && state.voiceEnabled) speakGuideReply(error.message);
    }
  }

  async function runVoiceDiscovery(intent) {
    const location = intent.destination || state.activeGuide?.trip?.destination || state.placeQuery;
    if (!location) {
      speakGuideReply(intent.reply || "Which city should I search?");
      return;
    }
    setPage("guide");
    setVoiceStatus(`Searching ${location}...`);
    let reply = "";
    if (intent.action === "weather") {
      const data = await API.getWeather({ location, start_date: intent.start_date, end_date: intent.end_date });
      const day = data.days?.[0];
      reply = `${data.location || location}: ${data.current_summary || day?.weather_summary || "Forecast available"}${data.current_temp_c != null ? `, ${Math.round(data.current_temp_c)} degrees Celsius` : ""}.${day?.temp_max_c != null ? ` Today’s high is ${Math.round(day.temp_max_c)} degrees.` : ""}`;
    } else if (intent.action === "hotel_search") {
      const data = await API.searchHotels({ location, budget: Number(intent.budget || 180), guest_count: Number(intent.travellers || 1), min_rating: 1, user_id: state.user?.user_id });
      const names = (data.hotels || []).slice(0, 4).map((hotel) => hotel.name).filter(Boolean);
      reply = data.count ? `I found ${data.count} stays in ${location}${names.length ? `, including ${names.join(", ")}` : ""}. ${data.pricing_note || "Check the provider for current rates and availability."}` : `I could not find stays in ${location} from the available sources.`;
    } else if (intent.action === "restaurant_search") {
      const data = await API.searchRestaurants({ location, cuisine: intent.cuisine || null, user_id: state.user?.user_id });
      const names = (data.restaurants || []).slice(0, 4).map((item) => item.name).filter(Boolean);
      reply = data.count ? `I found ${data.count} eateries in ${location}${names.length ? `, including ${names.join(", ")}` : ""}. These are provider listings; check recent reviews and opening hours.` : `I could not find eateries in ${location} from the available sources.`;
    } else {
      const data = await API.searchPlaces({ location, category: intent.category || null, user_id: state.user?.user_id });
      const names = (data.places || []).slice(0, 4).map((item) => item.name).filter(Boolean);
      reply = data.count ? `I found ${data.count} places in ${location}${names.length ? `, including ${names.join(", ")}` : ""}.` : `I could not find places in ${location} from the available sources.`;
    }
    speakGuideReply(reply);
  }

  async function updateVoiceTrip(intent) {
    const trip = state.activeGuide?.trip;
    if (!trip?.trip_id) return false;
    const updates = {};
    const start = intent.start_date || trip.start_date;
    let end = intent.end_date || trip.end_date;
    if (intent.duration_days) {
      const durationEnd = new Date(`${start}T12:00:00`);
      durationEnd.setDate(durationEnd.getDate() + Math.max(1, Number(intent.duration_days)) - 1);
      end = durationEnd.toISOString().slice(0, 10);
    }
    if (intent.start_date) updates.start_date = start;
    if (intent.end_date || intent.duration_days) updates.end_date = end;
    if (intent.travellers) updates.number_of_travellers = Number(intent.travellers);
    if (intent.travelling_with) updates.travelling_with = intent.travelling_with;
    if (intent.budget) updates.total_budget = Number(intent.budget);
    if (intent.currency) updates.currency = String(intent.currency).toUpperCase();
    if (!Object.keys(updates).length) return false;
    await API.updateTrip(trip.trip_id, updates);
    const refreshed = await API.loadTripGuide(trip.trip_id, state.user?.user_id);
    applyGuidePayload(refreshed, true);
    speakGuideReply(`I updated your trip details for ${trip.destination}.`);
    return true;
  }

  async function submitVoiceTripPlan() {
    const draft = state.voiceTripDraft || {};
    const button = $("plan-submit-btn");
    setGenerateButtonLoading(button, true);
    startAiGenAnimation();
    try {
      const response = await API.planGuidedTrip({
        place_query: state.placeQuery,
        start_date: draft.start_date,
        end_date: draft.end_date,
        total_budget: Number(draft.budget),
        currency: String(draft.currency || "INR").toUpperCase(),
        travellers: Number(draft.travellers),
        travelling_with: draft.travelling_with,
        user_id: state.user?.user_id || null,
        user_name: state.user?.name || null,
        gender: state.gender,
      });
      state.voiceTripDraft = {};
      await completeAiGenAnimation();
      applyGuidePayload(response, true);
      $("page-guide")?.classList.remove("voice-home");
    } catch (error) {
      stopAiGenAnimation();
      throw error;
    } finally {
      setGenerateButtonLoading(button, false);
    }
  }

  function mapsLink(lat, lon, query) {
    let destination = query || "";
    if (lat !== null && lat !== undefined && lon !== null && lon !== undefined) {
      destination = `${lat},${lon}`;
    }
    return `https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(destination)}`;
  }

  function mapsSearchLink(query) {
    return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query || "")}`;
  }

  function autoResizeTextarea(el) {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }

  /* ==================== AUTHENTICATION FLOW ==================== */
  function showAuthScreen() {
    state.user = null;
    $("auth-screen").style.display = "flex";
    $("main-app").style.display = "none";
    $("main-app").classList.remove("is-ready");
  }

  function getFirstName() {
    const raw = state.user?.name || "";
    const first = raw.trim().split(/\s+/)[0];
    return first ? ` ${first}` : "";
  }

  function convertCurrency(amount, fromCode, toCode) {
    const val = Number(amount || 0);
    const src = (fromCode || "USD").toUpperCase();
    const dst = (toCode || "USD").toUpperCase();
    if (src === dst) return val;
    const rates = state.fxRatesFromUsd || { USD: 1.0 };
    const rSrc = src === "USD" ? 1.0 : Number(rates[src] || 1.0);
    const rDst = dst === "USD" ? 1.0 : Number(rates[dst] || 1.0);
    return (val / (rSrc || 1.0)) * rDst;
  }

  function formatMoney(amount, code) {
    const c = (code || "USD").toUpperCase();
    const sym = CURRENCY_SYMBOLS[c] || `${c} `;
    const num = Number(amount || 0);
    const decimals = c === "JPY" || c === "KRW" || c === "INR" || num >= 100 ? 0 : 2;
    return `${sym}${num.toLocaleString(undefined, { maximumFractionDigits: decimals, minimumFractionDigits: decimals })}`;
  }

  async function loadLiveFxRates() {
    try {
      const res = await API.getCurrencyRates("USD");
      if (res && res.rates) {
        state.fxRatesFromUsd = res.rates;
        state.fxSource = res.source || "live";
        updateFxPreview();
      }
    } catch (_err) {
      state.fxSource = "fallback";
      updateFxPreview();
    }
  }

  function updateFxPreview() {
    const el = $("live-fx-preview");
    if (!el) return;
    const amount = Number($("plan-budget")?.value || 0);
    const curr = ($("plan-currency")?.value || "USD").toUpperCase();
    state.currency = curr;
    localStorage.setItem("tp_currency", curr);
    if (!amount || amount <= 0) {
      el.textContent = "Enter a budget to see live multi-currency equivalents.";
      return;
    }
    const samples = ["USD", "INR", "EUR", "GBP", "AED", "JPY"].filter((c) => c !== curr).slice(0, 4);
    const converted = samples.map((c) => `${formatMoney(convertCurrency(amount, curr, c), c)} ${c}`).join(" · ");
    const tag = state.fxSource && state.fxSource !== "fallback" ? "Live FX" : "FX";
    el.textContent = `${tag}: ≈ ${converted}`;
  }

  function getLocalGreeting(placeText, gender) {
    const clean = (placeText || "").trim();
    const shortCity = clean.split(",")[0].trim() || "your destination";
    const lower = clean.toLowerCase();
    const g = gender === "male" || gender === "female" ? gender : "neutral";

    const rules = [
      [["chennai", "madras", "tamil nadu", "pondicherry", "puducherry", "madurai", "ooty", "kodaikanal", "coimbatore"], {
        male: `Vanakkam machi! 🙏 Have a great time in ${shortCity} — Marina breeze & filter kaapi await!`,
        female: `Vanakkam! 🙏 Have a great time in ${shortCity} — coastal vibes & filter kaapi await!`,
        neutral: `Vanakkam! 🙏 Have a great time in ${shortCity}!`,
      }],
      [["mumbai", "bombay", "pune", "lonavala", "maharashtra"], {
        male: `Kya bhidu! 🌊 Aamchi ${shortCity} calling — full bole toh mazaa aayega!`,
        female: `Welcome to ${shortCity}! 🌊 Full bole toh mazaa aayega — Marine Drive vibes await!`,
        neutral: `Kya bhidu! 🌊 Welcome to ${shortCity} — iconic vibes await!`,
      }],
      [["bangalore", "bengaluru"], {
        male: `Namaskara macha! ☕ Namma Bengaluru vibes — epic weather & filter coffee await!`,
        female: `Namaskara! ☕ Welcome to Namma Bengaluru — dreamy weather & cozy cafes await!`,
        neutral: `Namaskara macha! ☕ Welcome to Namma Bengaluru!`,
      }],
      [["mysore", "mysuru", "coorg", "nandi hills", "hampi", "mangalore", "karnataka"], {
        male: `Namaskara macha! 👑 Royal ${shortCity} vibes await!`,
        female: `Namaskara! 👑 Royal ${shortCity} awaits — timeless memories ahead!`,
        neutral: `Namaskara! 👑 Welcome to royal ${shortCity}!`,
      }],
      [["goa", "panaji", "calangute", "anjuna", "palolem"], {
        male: `Susegad vibes only, bro! 🌴 Mog asundi — welcome to ${shortCity}!`,
        female: `Susegad vibes only! 🌴 Mog asundi — golden beaches await in ${shortCity}!`,
        neutral: `Susegad vibes only! 🌴 Mog asundi — welcome to ${shortCity}!`,
      }],
      [["hyderabad", "telangana"], {
        male: `Adaab miya! 🍛 Charminar, Irani chai & biryani await in ${shortCity}!`,
        female: `Adaab! 🍛 Royal ${shortCity} & legendary flavors await!`,
        neutral: `Adaab! 🍛 Welcome to ${shortCity}!`,
      }],
      [["kolkata", "calcutta", "darjeeling"], {
        male: `Nomoshkar bondhu! 🚋 City of Joy magic awaits in ${shortCity}!`,
        female: `Nomoshkar! 🚋 Soulful charm & sweet moments await in ${shortCity}!`,
        neutral: `Nomoshkar bondhu! 🚋 Welcome to ${shortCity}!`,
      }],
      [["delhi", "new delhi", "gurgaon", "noida"], {
        male: `Oye bhai, kya haal hai! 🔥 Dilli vibes & legendary street food await in ${shortCity}!`,
        female: `Heyy! 🔥 Heritage, markets & amazing food await in ${shortCity}!`,
        neutral: `Namaste! 🔥 Welcome to ${shortCity}!`,
      }],
      [["jaipur", "udaipur", "jodhpur", "jaisalmer", "rajasthan"], {
        male: `Khamma Ghani! 🏰 Padharo mhare des — royal forts await in ${shortCity}!`,
        female: `Khamma Ghani! 🏰 Padharo mhare des — dreamy palaces await in ${shortCity}!`,
        neutral: `Khamma Ghani! 🏰 Padharo mhare des — welcome to ${shortCity}!`,
      }],
      [["kerala", "munnar", "kochi", "alleppey", "wayanad"], {
        male: `Namaskaram chetta! 🌿 Welcome to God's Own Country — ${shortCity}!`,
        female: `Namaskaram! 🌿 Serene hills & backwaters await in ${shortCity}!`,
        neutral: `Namaskaram! 🌿 Welcome to ${shortCity}!`,
      }],
      [["paris", "france"], {
        male: `Bonjour mon ami! 🥐 C'est magnifique — welcome to ${shortCity}!`,
        female: `Bonjour ma belle! 🥐 C'est magnifique — welcome to ${shortCity}!`,
        neutral: `Bonjour! 🥐 Welcome to ${shortCity}!`,
      }],
      [["tokyo", "kyoto", "osaka", "japan"], {
        male: `Konnichiwa! 🗼 Sugoi adventure ahead in ${shortCity}!`,
        female: `Konnichiwa! 🌸 Magical streets & cafes await in ${shortCity}!`,
        neutral: `Konnichiwa! 🗼 Welcome to ${shortCity}!`,
      }],
      [["dubai", "uae"], {
        male: `Marhaba habibi! ✨ Yalla — ${shortCity} awaits!`,
        female: `Marhaba! ✨ Yalla — dazzling skylines await in ${shortCity}!`,
        neutral: `Marhaba! ✨ Welcome to ${shortCity}!`,
      }],
      [["london", "uk"], {
        male: `Cheers mate! 🎡 Have a brilliant time in ${shortCity}!`,
        female: `Hello lovely! 🎡 Have a brilliant time in ${shortCity}!`,
        neutral: `Cheers! 🎡 Welcome to ${shortCity}!`,
      }],
    ];

    for (const [kws, map] of rules) {
      if (kws.some((k) => lower.includes(k))) return map[g];
    }
    return `Have an amazing time exploring ${shortCity}! ✨`;
  }

  function refreshPersonaGreetings() {
    const g = state.gender || "neutral";
    const first = getFirstName();

    const step1 = $("step1-guide-greeting");
    if (step1) {
      if (g === "male") {
        step1.innerHTML = `Yoo man${escapeHtml(first)}! 🔥 Ready for an adventure? Where do you want to go — <strong>let's discuss it!</strong>`;
      } else if (g === "female") {
        step1.innerHTML = `Heyy beauty${escapeHtml(first)}! ✨ Where do you want to go next? Tell me your dream place and <strong>let's discuss it together!</strong>`;
      } else {
        step1.innerHTML = `Hey${escapeHtml(first)}! 🌟 Where do you want to go next? Tell me your dream spot and <strong>let's discuss it together!</strong>`;
      }
    }

    const step2 = $("step2-guide-greeting");
    if (step2) {
      const placeShort = state.selectedGeo?.short_name || (
        state.placeQuery
          ? (state.placeQuery.length > 50 ? `${state.placeQuery.slice(0, 50)}…` : state.placeQuery)
          : "that spot"
      );
      const localWish = getLocalGreeting(state.selectedGeo?.display_name || state.placeQuery, g);
      if (g === "male") {
        step2.innerHTML = `<strong>${escapeHtml(localWish)}</strong><br>Oh, <strong>${escapeHtml(placeShort)}</strong>?! Better choice${escapeHtml(first)} — you seriously have elite taste! 🔥 Drop your <strong>travel dates</strong> and <strong>budget</strong> below!`;
      } else if (g === "female") {
        step2.innerHTML = `<strong>${escapeHtml(localWish)}</strong><br>Omg <strong>${escapeHtml(placeShort)}</strong>!! Heyy beauty${escapeHtml(first)}, better choice — you have amazing taste! 💖 Tell me your <strong>travel dates</strong> and <strong>budget</strong> below!`;
      } else {
        step2.innerHTML = `<strong>${escapeHtml(localWish)}</strong><br>Oh, <strong>${escapeHtml(placeShort)}</strong>?! Better choice${escapeHtml(first)} — you have great taste! ✨ Share your <strong>travel dates</strong> and <strong>budget</strong> below!`;
      }
    }
  }

  function enterAuthenticatedApp(user) {
    state.user = user;
    state.gender = user.gender || localStorage.getItem("tp_guide_gender") || "neutral";
    $("auth-screen").style.display = "none";
    const app = $("main-app");
    app.style.display = "block";
    window.requestAnimationFrame(() => app.classList.add("is-ready"));

    const displayName = user.name || user.email || user.user_id || "Traveler";
    $("user-name-badge").textContent = displayName;
    if ($("plan-currency")) $("plan-currency").value = state.currency;

    refreshPersonaGreetings();
    refreshHealth();
    loadLiveFxRates();
    loadLocalAtmosphere();
    setPage("guide");
    setGuideStep("place");
    loadPreferencesIntoForm();
  }

  function loadLocalAtmosphere() {
    const hour = new Date().getHours();
    const phase = hour >= 5 && hour < 12 ? "morning" : hour >= 12 && hour < 17 ? "afternoon" : hour >= 17 && hour < 21 ? "evening" : "night";
    document.body.dataset.timePhase = phase;
    const firstName = getFirstName().trim() || "traveler";
    const greeting = phase === "morning" ? "Good morning" : phase === "afternoon" ? "Good afternoon" : phase === "evening" ? "Good evening" : "Good night";
    $("voice-home-title").textContent = `${greeting}, ${firstName}`;
    $("voice-home-subtitle").textContent = "Tell me where you want to go, and I will plan the trip with you.";
    if (!navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition(async (position) => {
      try {
        const location = await API.resolveFareOrigin(position.coords.latitude, position.coords.longitude);
        const weather = await API.getWeather({ location: location.origin });
        const temp = weather.current_apparent_c ?? weather.current_temp_c;
        const summary = weather.current_summary || weather.days?.[0]?.weather_summary || "current conditions";
        const mood = /rain|shower|storm/i.test(summary) ? "rainy" : Number(temp) >= 32 ? "hot" : /clear|sun|fair/i.test(summary) ? "sunny" : "mild";
        document.body.dataset.weatherMood = mood;
        const tempText = temp == null ? "" : `, feels like ${Math.round(temp)} degrees Celsius`;
        $("voice-home-subtitle").textContent = `${location.origin}: ${summary}${tempText}. I am ready to plan around the local conditions.`;
        state.currentWeather = weather;
        state.currentLocation = location.origin;
      } catch (_error) {
        document.body.dataset.weatherMood = "unknown";
      }
    }, () => {
      document.body.dataset.weatherMood = "unknown";
    }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 });
  }

  function setAuthMode(mode) {
    const isSignin = mode === "signin";
    $("tab-signin").classList.toggle("is-active", isSignin);
    $("tab-signup").classList.toggle("is-active", !isSignin);
    $("tab-signin")?.setAttribute("aria-selected", String(isSignin));
    $("tab-signup")?.setAttribute("aria-selected", String(!isSignin));
    $("signin-form").style.display = isSignin ? "flex" : "none";
    $("signup-form").style.display = isSignin ? "none" : "flex";
    setAuthError("");
  }

  function setAuthError(msg) {
    const box = $("auth-error-box");
    if (!box) return;
    if (!msg) {
      box.textContent = "";
      box.classList.remove("is-visible");
    } else {
      box.textContent = msg;
      box.classList.add("is-visible");
    }
  }

  async function bootstrapAuth() {
    const token = API.getToken();
    if (!token) {
      showAuthScreen();
      return;
    }
    try {
      const res = await API.me();
      if (res && res.user) {
        enterAuthenticatedApp(res.user);
      } else {
        API.setToken("");
        showAuthScreen();
      }
    } catch (_err) {
      API.setToken("");
      showAuthScreen();
    }
  }

  /* ==================== MOTION, COUNTERS, FAVORITES & AI LOADER ==================== */
  const prefersReducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function runWithViewTransition(callback) {
    if (typeof document.startViewTransition === "function" && !prefersReducedMotion()) {
      document.startViewTransition(callback);
    } else {
      callback();
    }
  }

  function getFavoritesSet() {
    try {
      return new Set(JSON.parse(localStorage.getItem("laya_favorites") || "[]"));
    } catch (_err) {
      return new Set();
    }
  }

  function syncFavoriteButtons() {
    const favs = getFavoritesSet();
    document.querySelectorAll(".heart-fav-btn[data-fav-id]").forEach((btn) => {
      const isFav = favs.has(btn.dataset.favId);
      btn.classList.toggle("is-favorited", isFav);
      btn.setAttribute("aria-pressed", String(isFav));
    });
  }

  function toggleFavorite(favId, btn) {
    if (!favId) return;
    const favs = getFavoritesSet();
    const adding = !favs.has(favId);
    if (adding) favs.add(favId);
    else favs.delete(favId);
    localStorage.setItem("laya_favorites", JSON.stringify([...favs]));
    if (btn) {
      btn.classList.toggle("is-favorited", adding);
      btn.setAttribute("aria-pressed", String(adding));
      btn.classList.remove("is-popping");
      void btn.offsetWidth;
      btn.classList.add("is-popping");
    }
    showToast(adding ? "Saved to your favorite spots ♥" : "Removed from favorites");
  }

  function animateCounter(el, target, formatter) {
    if (!el) return;
    const endVal = Number(target || 0);
    if (prefersReducedMotion() || endVal <= 0) {
      el.textContent = formatter ? formatter(endVal) : String(endVal);
      return;
    }
    const duration = 700;
    const startTime = performance.now();
    function tick(now) {
      const progress = Math.min(1, (now - startTime) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      const current = endVal * eased;
      el.textContent = formatter ? formatter(current) : String(Math.round(current));
      if (progress < 1) window.requestAnimationFrame(tick);
      else el.textContent = formatter ? formatter(endVal) : String(endVal);
    }
    window.requestAnimationFrame(tick);
  }

  function initScrollAndParallaxAnimations() {
    const revealEls = document.querySelectorAll(".scroll-reveal");
    if (prefersReducedMotion() || !("IntersectionObserver" in window)) {
      revealEls.forEach((el) => {
        el.classList.add("is-visible");
      });
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        });
      },
      { threshold: 0.12 }
    );
    revealEls.forEach((el) => observer.observe(el));

    // Parallax fallback for browsers without native CSS view-timeline support
    if (!CSS.supports("(animation-timeline: view()) and (animation-range: entry)")) {
      const hero = document.querySelector(".travel-hero");
      const heroImg = hero?.querySelector(".hero-bg-img");
      if (hero && heroImg) {
        const updateParallax = () => {
          const rect = hero.getBoundingClientRect();
          if (rect.bottom > 0 && rect.top < window.innerHeight) {
            const offset = Math.max(-22, Math.min(22, rect.top * -0.12));
            heroImg.style.transform = `scale(1.08) translateY(${offset}px)`;
          }
        };
        window.addEventListener("scroll", updateParallax, { passive: true });
        updateParallax();
      }
    }
  }

  const AI_GEN_STAGES = [
    { icon: "✈️", text: "Understanding your travel preferences...", pct: 24, stage: 0 },
    { icon: "🗺️", text: "Finding the best destinations...", pct: 52, stage: 1 },
    { icon: "🧭", text: "Optimizing your itinerary...", pct: 78, stage: 2 },
    { icon: "✨", text: "Preparing your personalized trip...", pct: 92, stage: 3 },
  ];
  let aiGenTimer = null;
  let aiGenStartAt = 0;

  function setGenerateButtonLoading(btn, isLoading) {
    if (!btn) return;
    btn.disabled = isLoading;
    btn.classList.toggle("is-loading", isLoading);
    btn.setAttribute("aria-busy", String(isLoading));
    const label = btn.querySelector(".btn-label");
    if (label) label.textContent = isLoading ? "Generating Trip..." : "✨ Generate My Trip →";
  }

  function setAiGenVisual(pct, icon, message, stageIdx) {
    const ring = $("ai-gen-ring-fg");
    const pctEl = $("ai-gen-pct");
    const iconEl = $("ai-gen-icon");
    const msgEl = $("ai-gen-message");
    const circumference = 326.73;
    if (ring) ring.style.strokeDashoffset = String(circumference * (1 - Math.max(0, Math.min(100, pct)) / 100));
    if (pctEl) pctEl.textContent = `${Math.round(pct)}%`;
    if (msgEl && message) msgEl.textContent = message;
    if (iconEl && icon && iconEl.textContent !== icon) {
      iconEl.textContent = icon;
      iconEl.classList.remove("is-swapping");
      void iconEl.offsetWidth;
      iconEl.classList.add("is-swapping");
    }
    document.querySelectorAll(".ai-gen-steps li").forEach((li, idx) => {
      li.classList.toggle("is-done", idx < stageIdx);
      li.classList.toggle("is-active", idx === stageIdx);
    });
  }

  function startAiGenAnimation() {
    const overlay = $("ai-gen-overlay");
    if (!overlay) return;
    window.clearInterval(aiGenTimer);
    aiGenStartAt = performance.now();
    overlay.hidden = false;
    let idx = 0;
    setAiGenVisual(AI_GEN_STAGES[0].pct, AI_GEN_STAGES[0].icon, AI_GEN_STAGES[0].text, 0);
    aiGenTimer = window.setInterval(() => {
      idx = Math.min(AI_GEN_STAGES.length - 1, idx + 1);
      const s = AI_GEN_STAGES[idx];
      setAiGenVisual(s.pct, s.icon, s.text, s.stage);
    }, 850);
  }

  async function completeAiGenAnimation() {
    const overlay = $("ai-gen-overlay");
    if (!overlay || overlay.hidden) return;
    const elapsed = performance.now() - aiGenStartAt;
    if (!prefersReducedMotion() && elapsed < 1200) {
      await new Promise((r) => window.setTimeout(r, 1200 - elapsed));
    }
    window.clearInterval(aiGenTimer);
    setAiGenVisual(100, "🎉", "Your personalized trip is ready!", 4);
    if (!prefersReducedMotion()) {
      await new Promise((r) => window.setTimeout(r, 320));
    }
    overlay.hidden = true;
  }

  function stopAiGenAnimation() {
    window.clearInterval(aiGenTimer);
    const overlay = $("ai-gen-overlay");
    if (overlay) overlay.hidden = true;
  }

  /* ==================== NAVIGATION & STEPS ==================== */
  function setPage(pageName) {
    runWithViewTransition(() => {
      state.activePage = pageName;
      $("main-app")?.classList.toggle("tool-active", pageName !== "guide");
      document.querySelectorAll(".seg-btn").forEach((btn) => {
        const isMatch = btn.dataset.page === pageName;
        btn.classList.toggle("is-active", isMatch);
        if (isMatch) btn.setAttribute("aria-current", "page");
        else btn.removeAttribute("aria-current");
      });
      document.querySelectorAll(".page-section").forEach((sec) => {
        sec.classList.toggle("is-active", sec.id === `page-${pageName}`);
      });
    });

    if (pageName === "trips") {
      loadTrips();
    } else if (pageName === "history") {
      loadHistory("hotels");
    }
  }

  function setGuideStep(step) {
    runWithViewTransition(() => {
      state.guideStep = step;
      $("guide-step-place")?.classList.toggle("is-active", step === "place");
      $("guide-step-details")?.classList.toggle("is-active", step === "details");
      $("guide-workspace")?.classList.toggle("is-active", step === "workspace");
    });

    if (step === "place") {
      refreshPersonaGreetings();
      window.setTimeout(() => $("place-blank-input")?.focus(), 80);
    } else if (step === "details") {
      const preview = state.selectedGeo?.display_name || (
        state.placeQuery.length > 120
          ? `${state.placeQuery.slice(0, 120)}…`
          : state.placeQuery
      );
      $("chosen-place-preview").textContent = preview || "Your Destination";
      refreshPersonaGreetings();
      updateFxPreview();
      window.setTimeout(() => $("plan-start-date")?.focus(), 80);
    }
  }

  function syncCompanionPills(value) {
    const val = (value || "").toLowerCase();
    document.querySelectorAll(".companion-pill[data-companion]").forEach((pill) => {
      pill.classList.toggle("is-active", pill.dataset.companion === val);
    });
  }

  function startNewTrip() {
    state.activeGuide = null;
    state.voiceTripDraft = {};
    state.placeQuery = "";
    state.selectedGeo = null;
    if ($("place-blank-input")) $("place-blank-input").value = "";
    if ($("plan-companions")) $("plan-companions").value = "";
    syncCompanionPills("");
    $("page-guide")?.classList.remove("voice-home");
    if ($("voice-manual-toggle")) $("voice-manual-toggle").textContent = "Voice focus mode";
    setPage("guide");
    setGuideStep("place");
  }

  async function refreshHealth() {
    const badge = $("db-health-pill");
    try {
      const h = await API.health();
      if (badge) {
        const connected = h.database === "connected";
        badge.textContent = connected ? "Atlas Live" : "Atlas Offline";
        badge.className = `status-pill ${connected ? "is-online" : "is-warn"}`;
      }
    } catch (_err) {
      if (badge) {
        badge.textContent = "API Offline";
        badge.className = "status-pill is-warn";
      }
    }
  }

  /* ==================== RENDERING AI TOURIST GUIDE ==================== */
  function renderBudgetStrip(breakdown) {
    const el = $("guide-budget-strip");
    if (!el || !breakdown) return;
    const baseCurr = (breakdown.currency || "USD").toUpperCase();
    const dispCurr = (state.displayCurrency || baseCurr).toUpperCase();

    const tot = convertCurrency(breakdown.total_budget, baseCurr, dispCurr);
    const stay = convertCurrency(breakdown.nightly_stay_budget, baseCurr, dispCurr);
    const food = convertCurrency(breakdown.daily_food_budget, baseCurr, dispCurr);
    const act = convertCurrency(breakdown.daily_activity_budget, baseCurr, dispCurr);

    el.innerHTML = `
      <div class="budget-pill"><span>Total Budget (${escapeHtml(dispCurr)})</span><strong data-kpi="tot">${escapeHtml(formatMoney(tot, dispCurr))}</strong></div>
      <div class="budget-pill"><span>Duration</span><strong data-kpi="days">${breakdown.days} Days</strong></div>
      <div class="budget-pill"><span>Stay Target</span><strong data-kpi="stay">${escapeHtml(formatMoney(stay, dispCurr))}/night</strong></div>
      <div class="budget-pill"><span>Food Target</span><strong data-kpi="food">${escapeHtml(formatMoney(food, dispCurr))}/day</strong></div>
      <div class="budget-pill"><span>Sights & Local</span><strong data-kpi="act">${escapeHtml(formatMoney(act, dispCurr))}/day</strong></div>
    `;
    animateCounter(el.querySelector('[data-kpi="tot"]'), tot, (v) => formatMoney(v, dispCurr));
    animateCounter(el.querySelector('[data-kpi="days"]'), breakdown.days, (v) => `${Math.max(1, Math.round(v))} Days`);
    animateCounter(el.querySelector('[data-kpi="stay"]'), stay, (v) => `${formatMoney(v, dispCurr)}/night`);
    animateCounter(el.querySelector('[data-kpi="food"]'), food, (v) => `${formatMoney(v, dispCurr)}/day`);
    animateCounter(el.querySelector('[data-kpi="act"]'), act, (v) => `${formatMoney(v, dispCurr)}/day`);
  }

  function renderWeatherStrip(forecast, advice) {
    const strip = $("guide-weather-strip");
    if (!strip) return;
    const days = forecast?.days || [];
    const hasCurrent = forecast?.current_temp_c !== null && forecast?.current_temp_c !== undefined;

    const currentHtml = hasCurrent
      ? `
      <div class="wx-live-now">
        <div class="wx-now-badge">LIVE RIGHT NOW</div>
        <div class="wx-now-temp">${Number(forecast.current_temp_c).toFixed(1)}°C</div>
        <div class="wx-now-meta">
          <strong>${escapeHtml(forecast.current_summary || "Live conditions")}</strong> ·
          Feels like ${forecast.current_apparent_c ?? "--"}°C ·
          Humidity ${forecast.current_humidity ?? "--"}% ·
          Wind ${forecast.current_wind_kmh ?? "--"} km/h
        </div>
      </div>`
      : "";

    if (days.length === 0 && !hasCurrent) {
      strip.innerHTML = `
        <div class="weather-strip-head">
          <strong>Weather & Packing Guide</strong>
          <span class="provider-chip">Open-Meteo</span>
        </div>
        <div class="muted-note">${escapeHtml(advice || "Pack comfortable layers for your trip.")}</div>
      `;
      return;
    }

    const cards = days
      .slice(0, 6)
      .map(
        (d) => `
        <div class="weather-mini-card">
          <div class="wx-date">${escapeHtml(d.date)}</div>
          <div class="wx-cond">${escapeHtml(d.weather_summary)}</div>
          <div class="wx-temp">
            <span class="wx-max">${d.temp_max_c ?? "--"}°</span> /
            <span class="wx-min">${d.temp_min_c ?? "--"}°C</span>
          </div>
          <div class="wx-rain">Rain: ${d.precipitation_probability_max ?? 0}%${d.uv_index_max ? ` · UV ${Number(d.uv_index_max).toFixed(0)}` : ""}</div>
          ${d.sunrise ? `<div class="wx-sun">☀ ${escapeHtml(d.sunrise)} · ☾ ${escapeHtml(d.sunset || "")}</div>` : ""}
        </div>`
      )
      .join("");

    strip.innerHTML = `
      <div class="weather-strip-head">
        <strong>Precise Live Weather · ${escapeHtml(forecast.location || "")}</strong>
        <span class="provider-chip">${escapeHtml(forecast.timezone || "open_meteo")}</span>
      </div>
      ${currentHtml}
      <div class="weather-mini-grid">${cards}</div>
      ${advice ? `<div class="wx-advice-note">${escapeHtml(advice)}</div>` : ""}
      ${forecast.note ? `<div class="muted-note">${escapeHtml(forecast.note)}</div>` : ""}
    `;
  }

  function renderDaysGuide(daysGuide, fallbackDest) {
    const container = $("guide-days-container");
    if (!container) return;
    container.classList.remove("is-drawn");
    if (!daysGuide || daysGuide.length === 0) {
      container.innerHTML = `<div class="empty-card">No day-by-day stops generated yet. Ask your AI Tourist Guide on the right to suggest places!</div>`;
      return;
    }

    const pinSvg = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5a2.5 2.5 0 1 1 0-5 2.5 2.5 0 0 1 0 5z"/></svg>`;
    const chevronSvg = `<svg class="day-chevron" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z" clip-rule="evenodd"/></svg>`;

    const daysHtml = daysGuide
      .map((day, dayIdx) => {
        const collapseId = `day-stops-panel-${dayIdx}`;
        const stopsHtml = (day.stops || [])
          .map((s, stopIdx) => {
            const slotLabel = escapeHtml((s.time_slot || "flexible").toUpperCase());
            const typeLabel = escapeHtml((s.item_type || "place").toUpperCase());
            const mapUrl = mapsLink(s.latitude, s.longitude, `${s.title} ${s.address || fallbackDest}`);
            const reviewsUrl = mapsSearchLink(`${s.title} ${s.address || fallbackDest}`);
            const ratingLine = s.rating ? `<p class="card-rating">★ ${Number(s.rating).toFixed(1)}${s.review_count ? ` · ${Number(s.review_count).toLocaleString()} reviews` : ""}</p>` : "";
            return `
            <div class="guide-stop-card" style="--stop-idx: ${stopIdx};">
              <div class="guide-stop-slot">
                <span class="slot-pill">${slotLabel}</span>
                <span class="type-badge-sm">${typeLabel}</span>
                <span class="stop-map-pin" title="Mapped stop">${pinSvg}</span>
              </div>
              <div class="guide-stop-body">
                <h4>${escapeHtml(s.title)}</h4>
                ${ratingLine}
                <p class="guide-tip-text">${escapeHtml(s.guide_tip)}</p>
                ${s.address ? `<p class="card-address">${escapeHtml(s.address)}</p>` : ""}
                <div class="guide-stop-links">
                  <a class="btn-outline-sm" href="${reviewsUrl}" target="_blank" rel="noopener">Reviews</a>
                  <a class="btn-outline-sm" href="${mapUrl}" target="_blank" rel="noopener">Directions ↗</a>
                  ${s.wikipedia_url ? `<a class="btn-outline-sm" href="${escapeHtml(s.wikipedia_url)}" target="_blank" rel="noopener">Wikipedia</a>` : ""}
                </div>
              </div>
            </div>`;
          })
          .join("");

        return `
        <div class="day-guide-card" style="--day-idx: ${dayIdx};">
          <span class="day-timeline-node" aria-hidden="true"></span>
          <div class="day-guide-head">
            <div>
              <h3>${escapeHtml(day.headline || `Day ${day.day_number}`)}</h3>
              <span class="day-date-sub">${escapeHtml(day.date || "")}</span>
            </div>
            <div class="day-head-right">
              ${day.weather_summary ? `<span class="day-wx-badge">${escapeHtml(day.weather_summary)}</span>` : ""}
              <button class="day-collapse-btn" type="button" aria-expanded="true" aria-controls="${collapseId}">
                <span>Day details</span>${chevronSvg}
              </button>
            </div>
          </div>
          <div id="${collapseId}" class="day-stops-collapse">
            <div class="day-stops-inner">
              <div class="day-stops-stack">${stopsHtml}</div>
            </div>
          </div>
        </div>`;
      })
      .join("");

    container.innerHTML = `<div class="timeline-track" aria-hidden="true"><div class="timeline-progress-line"></div></div>${daysHtml}`;
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        container.classList.add("is-drawn");
      });
    });
  }

  function renderGuideHotels(hotels, dest) {
    const grid = $("guide-hotels-grid");
    if (!grid) return;
    if (!hotels || hotels.length === 0) {
      grid.innerHTML = `<div class="empty-card">No live stays returned for this query — ask the AI Guide for alternative stay options!</div>`;
      return;
    }
    const favs = getFavoritesSet();
    grid.innerHTML = hotels
      .slice(0, 6)
      .map((h) => {
        const favId = `stay-${h.hotel_id || h.name}`;
        const isFav = favs.has(favId);
        const ratingBadge = h.rating
          ? `<span class="rating-pill">★ ${Number(h.rating).toFixed(1)}</span>`
          : `<span class="rating-pill is-neutral">Live Venue</span>`;
        const dispCurr = (state.displayCurrency || "USD").toUpperCase();
        let priceHtml = `<div class="price-tag is-unpriced">Check rates via map</div>`;
        if (h.price_per_night) {
          const converted = convertCurrency(h.price_per_night, h.currency || "USD", dispCurr);
          priceHtml = `<div class="price-tag">${escapeHtml(formatMoney(converted, dispCurr))}<span>/night</span></div>`;
        }
        const amenities = (h.amenities || [])
          .slice(0, 3)
          .map((a) => `<span class="amenity-chip">${escapeHtml(a)}</span>`)
          .join("");
        return `
        <article class="listing-card">
          <div class="card-banner card-banner-hotel">
            <span class="type-badge">${escapeHtml((h.hotel_type || "stay").toUpperCase())}</span>
            ${ratingBadge}
          </div>
          <button class="heart-fav-btn ${isFav ? "is-favorited" : ""}" type="button" data-fav-id="${escapeHtml(favId)}" aria-label="Save ${escapeHtml(h.name)} to favorites" aria-pressed="${isFav}">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/></svg>
          </button>
          <div class="card-body">
            <h3>${escapeHtml(h.name)}</h3>
            <p class="card-address">${escapeHtml(h.address || h.location || dest)}</p>
            <div class="chip-row">${amenities || `<span class="amenity-chip">${escapeHtml(h.source || "live")}</span>`}</div>
            <div class="card-footer">
              ${priceHtml}
              <a class="btn-outline-sm" href="${mapsSearchLink(`${h.name} ${dest}`)}" target="_blank" rel="noopener">Reviews</a>
              <a class="btn-orange-sm" href="${mapsLink(h.latitude, h.longitude, `${h.name} ${dest}`)}" target="_blank" rel="noopener">View on Map</a>
            </div>
          </div>
        </article>`;
      })
      .join("");
  }

  function appendChatMessage(role, text, cards) {
    state.chatHistory.push({ role, text, cards });
    renderChatMessages();
    if (role === "guide") speakGuideReply(text);
  }

  function renderChatMessages() {
    const box = $("chat-messages");
    if (!box) return;
    box.innerHTML = state.chatHistory
      .map((m) => {
        const isUser = m.role === "user";
        let extraHtml = "";
        if (!isUser && m.cards) {
          const allLinks = [
            ...(m.cards.places || []).slice(0, 3).map((p) => ({
              label: `📍 ${p.name}`,
              url: mapsLink(p.latitude, p.longitude, `${p.name} ${p.location}`),
            })),
            ...(m.cards.restaurants || []).slice(0, 3).map((r) => ({
              label: `🍽 ${r.name}`,
              url: mapsLink(r.latitude, r.longitude, `${r.name} ${r.location}`),
            })),
            ...(m.cards.hotels || []).slice(0, 2).map((h) => ({
              label: `🏨 ${h.name}`,
              url: mapsLink(h.latitude, h.longitude, `${h.name} ${h.location}`),
            })),
          ];
          if (allLinks.length > 0) {
            extraHtml = `<div class="chat-venue-chips">${allLinks
              .map(
                (lk) =>
                  `<a class="chat-venue-chip" href="${lk.url}" target="_blank" rel="noopener">${escapeHtml(lk.label)}</a>`
              )
              .join("")}</div>`;
          }
        }
        return `
        <div class="chat-bubble ${isUser ? "is-user" : "is-guide"}">
          <div class="chat-role">${isUser ? "You" : "Laya AI Guide"}</div>
          <div class="chat-text">${formatGuideMarkdown(m.text)}</div>
          ${extraHtml}
        </div>`;
      })
      .join("");
    box.scrollTop = box.scrollHeight;
  }

  function renderSuggestions(prompts) {
    const box = $("chat-suggestions");
    if (!box) return;
    box.innerHTML = (prompts || [])
      .map(
        (p) =>
          `<button class="suggestion-chip" type="button" data-prompt="${escapeHtml(p)}">${escapeHtml(p)}</button>`
      )
      .join("");
  }

  function applyGuidePayload(res, resetChat = true) {
    state.activeGuide = res;
    if (res.exchange_rates) {
      state.fxRatesFromUsd = res.exchange_rates;
    }
    const trip = res.trip || {};
    const dest = res.resolved_destination || trip.destination || "Your Destination";
    const tripCurr = (res.budget_breakdown?.currency || trip.currency || state.currency || "USD").toUpperCase();
    state.displayCurrency = tripCurr;
    if ($("workspace-currency-select")) $("workspace-currency-select").value = tripCurr;

    $("guide-dest-heading").textContent = dest;
    const withWhom = trip.travelling_with ? ` · ${trip.travelling_with}` : "";
    $("guide-meta-line").textContent = `${trip.start_date || ""} → ${trip.end_date || ""} · ${trip.number_of_travellers || 2} travelers${withWhom} · Total Budget: ${formatMoney(trip.total_budget || 0, tripCurr)}`;
    $("edit-trip-start").value = trip.start_date || "";
    $("edit-trip-end").value = trip.end_date || "";
    $("edit-trip-travellers").value = String(trip.number_of_travellers || 2);
    $("edit-trip-companions").value = (trip.travelling_with || "solo").toLowerCase();
    $("edit-trip-budget").value = String(trip.total_budget || 0);
    $("edit-trip-currency").value = tripCurr;

    renderBudgetStrip(res.budget_breakdown);
    renderWeatherStrip(res.weather, res.weather_advice);
    renderCityTips(res.india_city_guide);
    renderDaysGuide(res.days_guide, res.short_destination || dest);
    renderGuideHotels(res.hotels, res.short_destination || dest);
    renderSuggestions(res.suggested_prompts);

    if (resetChat) {
      state.chatHistory = [];
      appendChatMessage("guide", res.guide_message || `Welcome to ${dest}! Ask me anything about your trip.`);
    }

    setPage("guide");
    setGuideStep("workspace");
  }

  function renderCityTips(guide) {
    const panel = $("guide-city-tips");
    if (!panel) return;
    if (!guide) { panel.innerHTML = ""; panel.style.display = "none"; return; }
    panel.style.display = "block";
    const food = (guide.foods || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("");
    const transport = (guide.transit || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("");
    const query = encodeURIComponent(`${guide.city} public transport routes`);
    panel.innerHTML = `<h3>${escapeHtml(guide.city)} local guide</h3><p><strong>Local dishes to try</strong></p><ul>${food}</ul><p>These are regional specialties; ask for a current local recommendation if you have dietary needs.</p><p><strong>Getting around</strong></p><ul>${transport}</ul><a class="btn-outline-sm" href="https://www.google.com/maps/search/?api=1&query=${query}" target="_blank" rel="noopener">Explore local transit in Maps</a><small>City guide suggestions; routes and service status are not live in Laya.</small>`;
  }

  /* ==================== SAVED TRIPS & HISTORY ==================== */
  async function loadTrips() {
    const listEl = $("trips-list");
    if (!listEl || !state.user) return;
    listEl.innerHTML = `<div class="loading-card">Loading your saved trips from MongoDB Atlas...</div>`;
    try {
      const res = await API.listTrips({ user_id: state.user.user_id, limit: 25 });
      state.trips = res.trips || [];
      if (state.trips.length === 0) {
        listEl.innerHTML = `<div class="empty-card">No trips saved yet. Click <strong>+ Plan New Trip</strong> to start with your AI Tourist Guide!</div>`;
        return;
      }
      listEl.innerHTML = state.trips
        .map(
          (t) => `
        <div class="trip-card">
          <div class="trip-card-head">
            <div>
              <h3>${escapeHtml(t.destination)}</h3>
          <p>${escapeHtml(t.start_date)} → ${escapeHtml(t.end_date)} · ${t.number_of_travellers} travelers${t.travelling_with ? ` · ${escapeHtml(t.travelling_with)}` : ""} · ${escapeHtml(formatMoney(t.total_budget, t.currency || "USD"))}</p>
            </div>
            <span class="trip-status-pill status-${escapeHtml(t.status)}">${escapeHtml(t.status.toUpperCase())}</span>
          </div>
          <div class="trip-card-actions">
            <select class="trip-status-select" data-trip-id="${escapeHtml(t.trip_id)}">
              ${["planned", "active", "completed", "cancelled"]
                .map((s) => `<option value="${s}" ${t.status === s ? "selected" : ""}>${s}</option>`)
                .join("")}
            </select>
            <button class="btn-orange-sm js-open-trip-guide" type="button" data-trip-id="${escapeHtml(t.trip_id)}">Open in AI Guide</button>
          </div>
        </div>`
        )
        .join("");
    } catch (err) {
      listEl.innerHTML = `<div class="empty-card">${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadHistory(kind) {
    const box = $("history-list");
    if (!box || !state.user) return;
    document.querySelectorAll(".history-tab").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.kind === kind);
    });
    box.innerHTML = `<div class="loading-card">Loading ${escapeHtml(kind)} search history...</div>`;
    try {
      const res = await API.getSearchHistory({ search_kind: kind, user_id: state.user.user_id, limit: 15 });
      const rows = res.searches || [];
      if (rows.length === 0) {
        box.innerHTML = `<div class="empty-card">No ${escapeHtml(kind)} search history saved yet. Plan a trip in the AI Guide to populate live discoveries!</div>`;
        return;
      }
      box.innerHTML = rows
        .map((row) => {
          const count = (row.search_results || row.results || []).length;
          return `
          <div class="trip-card">
            <div class="trip-card-head">
              <div>
                <h3>${escapeHtml(row.location)}</h3>
                <p>${count} venues saved · ${escapeHtml(row.created_at || "")}</p>
              </div>
              <button class="btn-orange-sm js-plan-from-history" type="button" data-location="${escapeHtml(row.location)}">Plan Here →</button>
            </div>
          </div>`;
        })
        .join("");
    } catch (err) {
      box.innerHTML = `<div class="empty-card">${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadPreferencesIntoForm() {
    if (!state.user) return;
    try {
      const res = await API.getPreferences(state.user.user_id);
      const p = res.preferences;
      if (p) {
        $("pref-location").value = p.preferred_location || "";
        $("pref-rating").value = p.preferred_hotel_rating ?? 4.2;
        $("pref-budget").value = p.budget_per_night ?? 180;
        $("pref-type").value = p.preferred_hotel_type || "resort";
      }
    } catch (_err) {
      // Optional
    }
  }

  /* ==================== CHAT SUBMISSION ==================== */
  async function sendChatMessage(rawText) {
    const text = (rawText || "").trim();
    if (!text) return;

    appendChatMessage("user", text);
    const input = $("chat-input");
    if (input) {
      input.value = "";
      autoResizeTextarea(input);
      $("chat-char-count").textContent = "0 / 8000";
    }

    const typingText =
      state.gender === "male"
        ? "Hang tight bro, checking live spots for you..."
        : state.gender === "female"
        ? "One sec beauty, pulling together the best gems for you..."
        : "Checking live spots and crafting your answer...";
    state.chatHistory.push({ role: "guide", text: typingText, isTyping: true });
    renderChatMessages();

    const sendBtn = $("chat-send-btn");
    if (sendBtn) {
      sendBtn.disabled = true;
      sendBtn.textContent = "Thinking...";
    }

    try {
      const guide = state.activeGuide || {};
      const trip = guide.trip || {};
      const res = await API.chatWithGuide({
        message: text,
        trip_id: trip.trip_id || null,
        destination: guide.short_destination || trip.destination || state.placeQuery || null,
        start_date: trip.start_date || $("plan-start-date")?.value || null,
        end_date: trip.end_date || $("plan-end-date")?.value || null,
        total_budget: trip.total_budget || Number($("plan-budget")?.value || 1200),
        currency: trip.currency || state.displayCurrency || state.currency || "USD",
        user_id: state.user?.user_id || null,
        user_name: state.user?.name || null,
        gender: state.gender,
      });

      state.chatHistory = state.chatHistory.filter((m) => !m.isTyping);
      appendChatMessage("guide", res.reply, res.cards);
      if (res.india_city_guide) renderCityTips(res.india_city_guide);
      if (res.suggestions || res.suggested_prompts) {
        renderSuggestions(res.suggested_prompts || res.suggestions);
      }
      if (res.days_guide) {
        renderDaysGuide(res.days_guide, res.destination);
      }
      if (res.weather && res.weather.days) {
        renderWeatherStrip(res.weather, "");
      }
      if (res.budget_breakdown) {
        renderBudgetStrip(res.budget_breakdown);
      }
      if (res.trip) {
        state.activeGuide.trip = res.trip;
        state.activeGuide.short_destination = res.destination;
        const tripCurr = (res.trip.currency || state.displayCurrency || "USD").toUpperCase();
        $("guide-dest-heading").textContent = res.destination;
        $("guide-meta-line").textContent = `${res.trip.start_date} → ${res.trip.end_date} · ${res.trip.number_of_travellers} travelers · Total Budget: ${formatMoney(res.trip.total_budget || 0, tripCurr)}`;
      }
    } catch (err) {
      state.chatHistory = state.chatHistory.filter((m) => !m.isTyping);
      appendChatMessage("guide", `Aww, I hit a quick snag: ${err.message}`);
      showToast(err.message, true);
    } finally {
      if (sendBtn) {
        sendBtn.disabled = false;
        sendBtn.textContent = "Ask Guide →";
      }
    }
  }

  /* ==================== EVENT BINDINGS ==================== */
  function bindEvents() {
    $("main-voice-btn")?.addEventListener("click", () => {
      if (state.voiceSessionActive) stopVoiceSession();
      else startVoiceSession();
    });
    $("voice-manual-toggle")?.addEventListener("click", (event) => {
      const guide = $("page-guide");
      const voiceFocused = guide?.classList.toggle("voice-home") === true;
      event.currentTarget.textContent = voiceFocused ? "Show trip planning form" : "Voice focus mode";
    });
    $("voice-replies-btn")?.addEventListener("click", (event) => {
      state.voiceEnabled = !state.voiceEnabled;
      if (!state.voiceEnabled && window.speechSynthesis) window.speechSynthesis.cancel();
      event.currentTarget.setAttribute("aria-pressed", String(state.voiceEnabled));
      event.currentTarget.textContent = state.voiceEnabled ? "Replies on" : "Replies off";
    });
    document.querySelectorAll(".js-toggle-password").forEach((btn) => {
      btn.addEventListener("click", () => {
        const input = $(btn.dataset.target);
        if (!input) return;
        const show = input.type === "password";
        input.type = show ? "text" : "password";
        btn.textContent = show ? "Hide" : "Show";
        btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
      });
    });
    document.querySelectorAll(".companion-pill[data-companion]").forEach((pill) => {
      pill.addEventListener("click", () => {
        const val = pill.dataset.companion || "";
        if ($("plan-companions")) $("plan-companions").value = val;
        syncCompanionPills(val);
      });
    });
    $("plan-companions")?.addEventListener("change", (e) => {
      syncCompanionPills(e.target.value);
    });
    $("app-menu-toggle")?.addEventListener("click", (event) => {
      const menu = $("app-menu");
      const expanded = event.currentTarget.getAttribute("aria-expanded") === "true";
      event.currentTarget.setAttribute("aria-expanded", String(!expanded));
      menu.hidden = expanded;
    });
    document.addEventListener("click", (event) => {
      const wrap = document.querySelector(".app-menu-wrap");
      if (wrap && !wrap.contains(event.target)) {
        $("app-menu").hidden = true;
        $("app-menu-toggle")?.setAttribute("aria-expanded", "false");
      }
    });
    $("active-trip-edit-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const trip = state.activeGuide?.trip;
      if (!trip?.trip_id) return;
      const start = $("edit-trip-start").value;
      const end = $("edit-trip-end").value;
      if (!start || !end || end < start) {
        showToast("Choose valid trip dates; the end date must be on or after the start date.", true);
        return;
      }
      const button = event.currentTarget.querySelector("button[type=submit]");
      button.disabled = true;
      try {
        await API.updateTrip(trip.trip_id, {
          start_date: start,
          end_date: end,
          number_of_travellers: Number($("edit-trip-travellers").value),
          travelling_with: $("edit-trip-companions").value,
          total_budget: Number($("edit-trip-budget").value),
          currency: $("edit-trip-currency").value,
        });
        const refreshed = await API.loadTripGuide(trip.trip_id, state.user?.user_id);
        applyGuidePayload(refreshed, true);
        showToast("Trip dates, budget, and travelers updated.");
      } catch (error) {
        showToast(error.message, true);
      } finally {
        button.disabled = false;
      }
    });

    $("fare-current-location")?.addEventListener("click", () => {
      const help = $("fare-location-help");
      if (!navigator.geolocation) { help.textContent = "Location is unavailable in this browser. Enter your origin manually."; return; }
      help.textContent = "Requesting your location once…";
      navigator.geolocation.getCurrentPosition(async (position) => {
        try {
          const resolved = await API.resolveFareOrigin(position.coords.latitude, position.coords.longitude);
          $("fare-origin").value = resolved.origin;
          help.textContent = `Resolved nearby origin: ${resolved.display_name}. Edit it before searching if needed.`;
        } catch (err) { help.textContent = `${err.message} Enter your origin manually.`; }
      }, (err) => {
        help.textContent = err.code === 1 ? "Location permission was denied. Enter your origin manually or allow access and try again." : "Could not obtain your location. Enter your origin manually or try again.";
      }, { enableHighAccuracy: false, timeout: 12000, maximumAge: 0 });
    });
    $("fare-search-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const origin = $("fare-origin").value.trim();
      if (!origin) { $("fare-origin").focus(); return; }
      const results = $("fare-results");
      const button = $("fare-search-button");
      button.disabled = true;
      results.textContent = "Checking configured fare providers…";
      try {
        const data = await API.searchFares({ origin, destination: $("fare-destination").value.trim(), travel_date: $("fare-date").value, mode: $("fare-mode").value });
        const cards = (data.results || []).map((fare) => {
          const journey = fare.journey || {};
          const title = fare.mode === "trains" ? `${journey.train_name || "Train"} (${journey.train_number || ""})` : `${journey.origin || ""} → ${journey.destination || ""}`;
          const details = fare.mode === "trains"
            ? `${journey.origin || ""} → ${journey.destination || ""} · ${journey.departure || ""}–${journey.arrival || ""} · ${journey.class_code || ""}`
            : `${journey.origin || ""} → ${journey.destination || ""} · ${journey.stops ?? 0} stop(s)`;
          return `<article class="trip-card"><h3>${escapeHtml(title)} · ${escapeHtml(fare.status)}</h3><p><strong>${escapeHtml(fare.currency)} ${Number(fare.fare).toLocaleString()}</strong> · ${escapeHtml(fare.provider)}</p><p>${escapeHtml(details)}</p><small>Retrieved ${escapeHtml(fare.retrieved_at)}</small></article>`;
        }).join("");
        const notes = Object.entries(data.messages || {}).map(([mode, message]) => `<p><strong>${escapeHtml(mode)}:</strong> ${escapeHtml(message)}</p>`).join("");
        const best = data.comparison?.winner;
        const comparison = best ? `<div class="panel-card"><h3>${data.comparison.status === "compared" ? "Best balanced option" : "Best available option"}: ${escapeHtml(best.mode)}</h3><p><strong>${escapeHtml(best.currency)} ${Number(best.fare).toLocaleString()}</strong> · ${escapeHtml(best.provider)}</p><p>${escapeHtml(data.comparison.explanation)}</p></div>` : `<p>${escapeHtml(data.comparison?.explanation || "No comparison was possible.")}</p>`;
        results.innerHTML = `<h2>Fare results</h2>${comparison}${cards || "<p>No fares returned by configured providers.</p>"}${notes}<p class="wizard-hint">Train fare data is supplied by RailCore, an independent provider and not an official IRCTC source. Confirm fare details with the official railway service. Laya does not book tickets.</p>`;
        if (state.voiceSessionActive) speakGuideReply(best ? `The best available option is ${best.mode}, for ${best.currency} ${Number(best.fare).toLocaleString()}. ${data.comparison.explanation || ""}` : data.comparison?.explanation || "I could not find fare offers for that route.");
      } catch (err) {
        results.textContent = err.message;
        if (state.voiceSessionActive) speakGuideReply(err.message);
      }
      finally { button.disabled = false; }
    });
    const fareDate = $("fare-date");
    if (fareDate) { fareDate.min = new Date().toISOString().slice(0, 10); fareDate.value = fareDate.min; }
    // Auth Tabs & Forms
    $("tab-signin")?.addEventListener("click", () => setAuthMode("signin"));
    $("tab-signup")?.addEventListener("click", () => setAuthMode("signup"));

    $("signin-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      setAuthError("");
      const btn = $("signin-submit-btn");
      btn.disabled = true;
      btn.textContent = "SIGNING IN...";
      try {
        const res = await API.login({
          email: $("signin-email").value.trim(),
          password: $("signin-password").value,
        });
        API.setToken(res.token);
        showToast(`Welcome back, ${res.user.name || res.user.user_id}!`);
        enterAuthenticatedApp(res.user);
      } catch (err) {
        setAuthError(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "SIGN IN TO LAYA →";
      }
    });

    $("signup-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      setAuthError("");
      const btn = $("signup-submit-btn");
      btn.disabled = true;
      btn.textContent = "CREATING ACCOUNT...";
      try {
        const res = await API.register({
          name: $("signup-name").value.trim(),
          email: $("signup-email").value.trim(),
          password: $("signup-password").value,
        });
        API.setToken(res.token);
        showToast(`Account created! Welcome, ${res.user.name}!`);
        enterAuthenticatedApp(res.user);
      } catch (err) {
        setAuthError(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "CREATE ACCOUNT & CONTINUE →";
      }
    });

    $("signout-btn")?.addEventListener("click", async () => {
      stopVoiceSession();
      try {
        await API.logout();
      } catch (_err) {
        // Ignore
      }
      API.setToken("");
      state.activeGuide = null;
      state.chatHistory = [];
      showAuthScreen();
      showToast("Signed out safely.");
    });

    // 3D Intro Controls
    $("preview-intro-btn")?.addEventListener("click", () => window.LayaIntro?.start());
    $("replay-intro-btn")?.addEventListener("click", () => window.LayaIntro?.start());
    $("skip-intro-btn")?.addEventListener("click", () => window.LayaIntro?.skip());

    // Segmented Navbar Toggles
    document.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        setPage(btn.dataset.page);
        $("app-menu").hidden = true;
        $("app-menu-toggle")?.setAttribute("aria-expanded", "false");
      });
    });

    // Step 1: "Plan your trip to _____" + Live Place Disambiguation
    const placeInput = $("place-blank-input");
    const suggestBox = $("place-suggestions-box");
    let suggestTimer = null;
    let lastSuggestSeq = 0;

    function hidePlaceSuggestions() {
      if (suggestBox) {
        suggestBox.innerHTML = "";
        suggestBox.classList.remove("is-open");
      }
    }

    function quickPlaceMatches(query) {
      const normalized = query.trim().toLocaleLowerCase();
      return QUICK_PLACE_SUGGESTIONS.filter((place) =>
        place.aliases.some((alias) => alias.startsWith(normalized))
      );
    }

    function renderPlaceSuggestions(items, heading) {
      if (!suggestBox) return;
      suggestBox._items = items;
      suggestBox.innerHTML = `
        <div class="suggest-head">${escapeHtml(heading)}</div>
        ${items.map((place, idx) => `
          <button class="suggest-item" type="button" data-idx="${idx}">
            <div>
              <strong>${escapeHtml(place.short_name)}</strong>
              <span>${escapeHtml(place.subtitle || place.display_name)}</span>
            </div>
            <span class="suggest-type">${escapeHtml(place.place_type || "Place")}</span>
          </button>`).join("")}
      `;
      suggestBox.classList.add("is-open");
    }

    async function fetchPlaceSuggestions(rawVal) {
      const q = (rawVal || "").trim();
      const seq = ++lastSuggestSeq;
      if (q.length < 2 || q.length > 90) {
        hidePlaceSuggestions();
        return;
      }
      const quickMatches = quickPlaceMatches(q);
      if (quickMatches.length) renderPlaceSuggestions(quickMatches, "Quick matches · India");
      else if (suggestBox) {
        suggestBox._items = [];
        suggestBox.innerHTML = `<div class="suggest-head">Searching city and region matches…</div>`;
        suggestBox.classList.add("is-open");
      }
      try {
        const res = await API.suggestPlaces(q, 6);
        if (seq !== lastSuggestSeq) return;
        const liveMatches = res.suggestions || [];
        const seen = new Set(quickMatches.map((place) => place.display_name.toLocaleLowerCase()));
        const merged = [...quickMatches];
        for (const place of liveMatches) {
          const key = String(place.display_name || "").toLocaleLowerCase();
          if (key && !seen.has(key)) {
            seen.add(key);
            merged.push(place);
          }
        }
        if (merged.length) renderPlaceSuggestions(merged.slice(0, 8), "Choose the city or region you mean");
        else if (suggestBox) {
          suggestBox._items = [];
          suggestBox.innerHTML = `<div class="suggest-head">No matches yet. Try a longer city or region name.</div>`;
          suggestBox.classList.add("is-open");
        }
      } catch (_err) {
        if (seq !== lastSuggestSeq) return;
        if (!quickMatches.length && suggestBox) {
          suggestBox._items = [];
          suggestBox.innerHTML = `<div class="suggest-head">Live place search is unavailable. Keep typing the full destination.</div>`;
          suggestBox.classList.add("is-open");
        }
      }
    }

    suggestBox?.addEventListener("click", (e) => {
      const itemBtn = e.target.closest(".suggest-item");
      if (!itemBtn || !suggestBox._items) return;
      const picked = suggestBox._items[Number(itemBtn.dataset.idx)];
      if (!picked) return;
      lastSuggestSeq += 1;
      state.selectedGeo = picked;
      state.placeQuery = picked.display_name;
      if (placeInput) {
        placeInput.value = picked.display_name;
        autoResizeTextarea(placeInput);
        $("place-char-count").textContent = `${placeInput.value.length} / 4000 chars`;
      }
      hidePlaceSuggestions();
      setGuideStep("details");
    });

    placeInput?.addEventListener("input", () => {
      state.selectedGeo = null;
      autoResizeTextarea(placeInput);
      $("place-char-count").textContent = `${placeInput.value.length} / 4000 chars`;
      window.clearTimeout(suggestTimer);
      suggestTimer = window.setTimeout(() => fetchPlaceSuggestions(placeInput.value), 260);
    });
    placeInput?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        hidePlaceSuggestions();
        $("step-place-form")?.requestSubmit();
      }
    });

    // Delegated Heart Favorite + Curated Destination Cards + Day Expand/Collapse
    document.addEventListener("click", (e) => {
      const heartBtn = e.target.closest(".heart-fav-btn");
      if (heartBtn) {
        e.stopPropagation();
        toggleFavorite(heartBtn.dataset.favId, heartBtn);
        return;
      }
      const destBtn = e.target.closest(".dest-card-trigger[data-place]");
      if (destBtn && placeInput) {
        state.selectedGeo = null;
        placeInput.value = destBtn.dataset.place || "";
        autoResizeTextarea(placeInput);
        $("place-char-count").textContent = `${placeInput.value.length} / 4000 chars`;
        state.placeQuery = placeInput.value.trim();
        hidePlaceSuggestions();
        setGuideStep("details");
        return;
      }
      const collapseBtn = e.target.closest(".day-collapse-btn");
      if (collapseBtn) {
        const targetId = collapseBtn.getAttribute("aria-controls");
        const panel = targetId ? $(targetId) : null;
        if (!panel) return;
        const expanded = collapseBtn.getAttribute("aria-expanded") === "true";
        collapseBtn.setAttribute("aria-expanded", String(!expanded));
        panel.classList.toggle("is-collapsed", expanded);
      }
    });

    document.querySelectorAll(".vibe-chip[data-place]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!placeInput) return;
        state.selectedGeo = null;
        placeInput.value = btn.dataset.place || "";
        autoResizeTextarea(placeInput);
        $("place-char-count").textContent = `${placeInput.value.length} / 4000 chars`;
        state.placeQuery = placeInput.value.trim();
        hidePlaceSuggestions();
        setGuideStep("details");
      });
    });

    $("step-place-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const val = (placeInput?.value || "").trim();
      if (!val) {
        showToast("Please fill in where you want to plan your trip.", true);
        return;
      }
      state.placeQuery = val;
      hidePlaceSuggestions();
      setGuideStep("details");
    });

    $("plan-budget")?.addEventListener("input", updateFxPreview);
    $("plan-currency")?.addEventListener("change", updateFxPreview);

    $("workspace-currency-select")?.addEventListener("change", (e) => {
      state.displayCurrency = (e.target.value || "USD").toUpperCase();
      if (state.activeGuide) {
        const g = state.activeGuide;
        const trip = g.trip || {};
        const baseCurr = (g.budget_breakdown?.currency || trip.currency || "USD").toUpperCase();
        const convTotal = convertCurrency(trip.total_budget || 0, baseCurr, state.displayCurrency);
        $("guide-meta-line").textContent = `${trip.start_date || ""} to ${trip.end_date || ""} | ${trip.number_of_travellers || 2} travelers${trip.travelling_with ? ` | ${trip.travelling_with}` : ""} | Total Budget: ${formatMoney(convTotal, state.displayCurrency)}`;
        renderBudgetStrip(g.budget_breakdown);
        renderGuideHotels(g.hotels, g.short_destination || trip.destination || "");
      }
    });

    $("change-place-btn")?.addEventListener("click", startNewTrip);
    $("new-trip-plan-btn")?.addEventListener("click", startNewTrip);
    $("trips-new-btn")?.addEventListener("click", startNewTrip);

    // Step 2: Dates & Budget -> Launch AI Tourist Guide
    $("step-details-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const start = $("plan-start-date").value;
      const end = $("plan-end-date").value;
      const budget = Number($("plan-budget").value);
      const travellers = Number($("plan-travellers").value || 2);
      const travellingWith = $("plan-companions").value;

      if (!start || !end) {
        showToast("Please select your travel start and end dates.", true);
        return;
      }
      if (end < start) {
        showToast("End date must be on or after start date.", true);
        return;
      }
      if (!budget || budget <= 0) {
        showToast("Please enter a valid trip budget.", true);
        return;
      }

      if (!travellingWith) {
        showToast("Choose who you are traveling with so I can tailor the plan.", true);
        return;
      }

      const btn = $("plan-submit-btn");
      setGenerateButtonLoading(btn, true);
      startAiGenAnimation();
      try {
        const chosenCurrency = ($("plan-currency")?.value || state.currency || "USD").toUpperCase();
        const res = await API.planGuidedTrip({
          place_query: state.placeQuery,
          start_date: start,
          end_date: end,
          total_budget: budget,
          currency: chosenCurrency,
          travellers,
          travelling_with: travellingWith,
          latitude: state.selectedGeo?.latitude ?? null,
          longitude: state.selectedGeo?.longitude ?? null,
          bounding_box: state.selectedGeo?.bounding_box ?? null,
          resolved_label: state.selectedGeo?.display_name ?? null,
          user_id: state.user?.user_id || null,
          user_name: state.user?.name || null,
          gender: state.gender,
        });
        await completeAiGenAnimation();
        applyGuidePayload(res, true);
        showToast("Your AI Tourist Guide is ready & saved to MongoDB Atlas!");
      } catch (err) {
        stopAiGenAnimation();
        showToast(err.message, true);
      } finally {
        setGenerateButtonLoading(btn, false);
      }
    });

    // Step 3: AI Guide Chat
    const chatInput = $("chat-input");
    chatInput?.addEventListener("input", () => {
      autoResizeTextarea(chatInput);
      $("chat-char-count").textContent = `${chatInput.value.length} / 8000`;
    });
    chatInput?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        $("chat-form")?.requestSubmit();
      }
    });

    $("chat-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      sendChatMessage($("chat-input")?.value);
    });

    $("chat-suggestions")?.addEventListener("click", (e) => {
      const chip = e.target.closest(".suggestion-chip");
      if (chip) {
        sendChatMessage(chip.dataset.prompt);
      }
    });

    // Delegated Saved Trips Events
    $("trips-list")?.addEventListener("change", async (e) => {
      const sel = e.target.closest(".trip-status-select");
      if (!sel) return;
      try {
        await API.updateTrip(sel.dataset.tripId, { status: sel.value });
        showToast(`Trip status updated to ${sel.value}`);
        loadTrips();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("trips-list")?.addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-open-trip-guide");
      if (!btn) return;
      btn.disabled = true;
      btn.textContent = "Opening...";
      try {
        const res = await API.loadTripGuide(btn.dataset.tripId, state.user?.user_id);
        applyGuidePayload(res, true);
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "Open in AI Guide";
      }
    });

    // Preferences & History
    document.querySelectorAll(".history-tab").forEach((btn) => {
      btn.addEventListener("click", () => loadHistory(btn.dataset.kind));
    });

    $("history-list")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".js-plan-from-history");
      if (!btn) return;
      const loc = btn.dataset.location || "";
      if ($("place-blank-input")) {
        $("place-blank-input").value = loc;
        autoResizeTextarea($("place-blank-input"));
      }
      state.placeQuery = loc;
      setPage("guide");
      setGuideStep("details");
    });

    $("prefs-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.user) return;
      try {
        await API.savePreferences({
          user_id: state.user.user_id,
          preferred_location: $("pref-location").value.trim(),
          preferred_hotel_rating: Number($("pref-rating").value),
          budget_per_night: Number($("pref-budget").value),
          preferred_hotel_type: $("pref-type").value,
        });
        showToast("Travel preferences saved to MongoDB Atlas!");
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  window.LayaSelectDestinationFromIntro = function (placeQuery) {
    if (!placeQuery) return;
    const placeInput = $("place-blank-input");
    state.selectedGeo = null;
    state.placeQuery = placeQuery;
    if (placeInput) {
      placeInput.value = placeQuery;
      autoResizeTextarea(placeInput);
      if ($("place-char-count")) {
        $("place-char-count").textContent = `${placeInput.value.length} / 4000 chars`;
      }
    }
    if (state.user) {
      setPage("guide");
      setGuideStep("details");
      showToast("Destination selected from 3D Universe!");
    } else {
      showToast("Sign in to continue planning your selected destination!");
    }
  };

  document.addEventListener("DOMContentLoaded", () => {
    const start = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10);
    const end = new Date(Date.now() + 10 * 86400000).toISOString().slice(0, 10);
    if ($("plan-start-date")) $("plan-start-date").value = start;
    if ($("plan-end-date")) $("plan-end-date").value = end;

    bindEvents();
    syncFavoriteButtons();
    initScrollAndParallaxAnimations();
    bootstrapAuth();
  });
})();
