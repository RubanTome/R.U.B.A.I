// R.U.B.A.I : logique de l'interface.
//
// Cycle : on maintient Espace (ou on appuie sur Entrée / clique le réacteur)
//   -> le navigateur transcrit la voix (Web Speech API, en français)
//   -> le texte part au serveur, qui interroge Claude
//   -> la réponse s'affiche et est lue à voix haute (synthèse vocale du navigateur).

(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const core = $("core");
  const statusEl = $("status");
  const liveEl = $("live");
  const logEl = $("log");
  const banner = $("banner");
  const voiceToggle = $("voice-toggle");
  const textForm = $("text-form");
  const textInput = $("text-input");

  const IDLE_HINT = 'Maintiens <kbd>Espace</kbd> ou appuie sur <kbd>Entrée</kbd> pour parler';

  // ---------------------------------------------------------------- état
  let state = "idle"; // idle | listening | thinking | speaking

  function setState(next, message) {
    state = next;
    core.dataset.state = next;
    const labels = {
      idle: IDLE_HINT,
      listening: "Je t'écoute… (relâche Espace ou appuie sur Entrée pour envoyer)",
      thinking: "Je réfléchis…",
      speaking: "Je réponds… (Échap pour couper)",
    };
    statusEl.innerHTML = message || labels[next];
  }

  function showBanner(html) {
    banner.innerHTML = html;
    banner.hidden = false;
  }

  function addMessage(role, text) {
    const div = document.createElement("div");
    div.className = `msg ${role}`;
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = role === "user" ? "TOI" : role === "assistant" ? "R.U.B.A.I" : "ERREUR";
    div.append(who, document.createTextNode(text));
    logEl.append(div);
    logEl.scrollTop = logEl.scrollHeight;
  }

  // ------------------------------------------------------ synthèse vocale
  let frenchVoice = null;

  function pickVoice() {
    const voices = window.speechSynthesis ? speechSynthesis.getVoices() : [];
    const fr = voices.filter((v) => v.lang && v.lang.toLowerCase().startsWith("fr"));
    // Les voix « Google », « Natural » ou « Online » sont souvent les plus naturelles.
    frenchVoice =
      fr.find((v) => /natural|online|google/i.test(v.name)) || fr[0] || null;
  }

  if (window.speechSynthesis) {
    pickVoice();
    speechSynthesis.onvoiceschanged = pickVoice;
  }

  function stopSpeaking() {
    if (window.speechSynthesis) speechSynthesis.cancel();
    if (state === "speaking") setState("idle");
  }

  function speak(text) {
    if (!voiceToggle.checked || !window.speechSynthesis || !text) {
      setState("idle");
      return;
    }
    speechSynthesis.cancel();
    // On découpe en phrases : Chrome coupe parfois les textes longs.
    const sentences = text.match(/[^.!?…]+[.!?…]*\s*/g) || [text];
    sentences.forEach((sentence, i) => {
      const u = new SpeechSynthesisUtterance(sentence.trim());
      u.lang = "fr-FR";
      if (frenchVoice) u.voice = frenchVoice;
      u.rate = 1.05;
      if (i === 0) u.onstart = () => setState("speaking");
      if (i === sentences.length - 1) {
        u.onend = () => state === "speaking" && setState("idle");
        u.onerror = () => state === "speaking" && setState("idle");
      }
      speechSynthesis.speak(u);
    });
  }

  // ------------------------------------------------------ appel au serveur
  async function send(text) {
    text = text.trim();
    if (!text) {
      setState("idle", "Je n'ai rien entendu. " + IDLE_HINT);
      return;
    }
    addMessage("user", text);
    setState("thinking");
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Erreur serveur (${res.status})`);
      addMessage("assistant", data.reply);
      speak(data.reply);
    } catch (err) {
      addMessage("error", err.message);
      setState("idle");
    }
  }

  // ------------------------------------------- reconnaissance vocale (micro)
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let wantListening = false; // l'utilisateur veut-il encore parler ?
  let finalText = "";
  let interimText = "";

  if (!SpeechRecognition) {
    showBanner(
      "Ton navigateur ne gère pas la reconnaissance vocale. Utilise <b>Chrome</b> ou <b>Edge</b>, " +
        "ou écris ta question en bas."
    );
  } else {
    recognition = new SpeechRecognition();
    recognition.lang = "fr-FR";
    recognition.continuous = true;
    recognition.interimResults = true;

    recognition.onresult = (event) => {
      interimText = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const r = event.results[i];
        if (r.isFinal) finalText += r[0].transcript + " ";
        else interimText += r[0].transcript;
      }
      liveEl.textContent = (finalText + interimText).trim();
    };

    recognition.onerror = (event) => {
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        wantListening = false;
        showBanner(
          "Accès au micro refusé. Autorise le micro pour ce site (icône à gauche de l'adresse). " +
            "Note : le micro ne fonctionne que sur <b>localhost</b> ou en <b>HTTPS</b>."
        );
      } else if (event.error === "network") {
        wantListening = false;
        showBanner("La reconnaissance vocale a besoin d'Internet (elle passe par le service de ton navigateur).");
      }
      // « no-speech » et « aborted » : rien de grave, on laisse onend gérer.
    };

    recognition.onend = () => {
      if (wantListening) {
        // Le navigateur a coupé tout seul (silence) alors qu'on parle encore : on relance.
        try { recognition.start(); } catch (_) { /* déjà relancé */ }
        return;
      }
      const text = (finalText + " " + interimText).trim();
      finalText = "";
      interimText = "";
      liveEl.textContent = "";
      if (state === "listening") send(text);
    };
  }

  function startListening() {
    if (!recognition || state === "listening" || state === "thinking") return;
    stopSpeaking(); // on coupe la parole de R.U.B.A.I si on lui parle
    finalText = "";
    interimText = "";
    liveEl.textContent = "";
    wantListening = true;
    setState("listening");
    try {
      recognition.start();
    } catch (_) {
      /* déjà démarrée */
    }
  }

  function stopListening() {
    if (!recognition || state !== "listening") return;
    wantListening = false;
    recognition.stop(); // déclenche onend -> envoi
  }

  function toggleListening() {
    if (state === "listening") stopListening();
    else startListening();
  }

  // ------------------------------------------------------------- clavier
  function typingInField(e) {
    const t = e.target;
    return t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable);
  }

  document.addEventListener("keydown", (e) => {
    if (typingInField(e)) return;
    if (e.code === "Space") {
      e.preventDefault();
      if (!e.repeat) startListening(); // maintenir Espace = parler
    } else if (e.code === "Enter" || e.code === "NumpadEnter") {
      e.preventDefault();
      if (!e.repeat) toggleListening(); // Entrée = démarrer / arrêter
    } else if (e.code === "Escape") {
      stopSpeaking();
    }
  });

  document.addEventListener("keyup", (e) => {
    if (typingInField(e)) return;
    if (e.code === "Space") {
      e.preventDefault();
      stopListening();
    }
  });

  core.addEventListener("click", toggleListening);
  // Évite qu'Espace/Entrée « cliquent » aussi le bouton quand il a le focus.
  core.addEventListener("keydown", (e) => e.preventDefault());
  core.addEventListener("keyup", (e) => e.preventDefault());

  textForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = textInput.value;
    textInput.value = "";
    textInput.blur();
    if (state !== "thinking") send(text);
  });

  $("reset-btn").addEventListener("click", async () => {
    stopSpeaking();
    await fetch("/api/reset", { method: "POST" });
    logEl.innerHTML = "";
    setState("idle");
  });

  // ------------------------------------------------------- démarrage
  fetch("/api/health")
    .then((r) => r.json())
    .then((h) => {
      if (!h.api_key) {
        showBanner(
          "Aucune clé API Claude détectée. Copie <code>.env.example</code> en <code>.env</code>, " +
            "colle ta clé dans <code>ANTHROPIC_API_KEY</code>, puis relance l'appli."
        );
      }
    })
    .catch(() => showBanner("Le serveur R.U.B.A.I ne répond pas."));

  setState("idle");
})();
