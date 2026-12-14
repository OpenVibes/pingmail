(() => {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---- Dispatch-signal hero canvas ----
  const canvas = document.getElementById("signal-canvas");
  if (canvas) {
    const ctx = canvas.getContext("2d");
    let w = 0, h = 0, raf = 0, visible = true;
    const pointer = { x: -9999, y: -9999 };
    const pulses = [];

    const resize = () => {
      const r = canvas.parentElement.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = r.width;
      h = r.height;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    addEventListener("resize", resize);

    const step = 64;
    for (let i = 0; i < 16; i++) {
      pulses.push({
        x: Math.floor(Math.random() * 24) * step,
        y: Math.floor(Math.random() * 14) * step,
        vx: i % 2 === 0 ? 1.4 : 0,
        vy: i % 2 === 1 ? 1.4 : 0,
        life: Math.random() * 120,
      });
    }

    const hero = canvas.parentElement;
    hero.addEventListener("pointermove", (e) => {
      const r = hero.getBoundingClientRect();
      pointer.x = e.clientX - r.left;
      pointer.y = e.clientY - r.top;
    });
    hero.addEventListener("pointerleave", () => {
      pointer.x = -9999;
      pointer.y = -9999;
    });

    const io = new IntersectionObserver((entries) => {
      visible = entries[0].isIntersecting;
      if (visible && !reduced && !raf) raf = requestAnimationFrame(draw);
    });
    io.observe(hero);

    function draw() {
      raf = 0;
      if (!visible || document.hidden) return;
      ctx.clearRect(0, 0, w, h);

      for (let x = step / 2; x < w; x += step) {
        for (let y = step / 2; y < h; y += step) {
          const dist = Math.hypot(x - pointer.x, y - pointer.y);
          const near = Math.max(0, 1 - dist / 220);
          ctx.fillStyle = near > 0.05
            ? `rgba(34, 199, 184, ${0.14 + near * 0.55})`
            : "rgba(42, 53, 56, 0.5)";
          ctx.beginPath();
          ctx.arc(x, y, 1.4 + near * 1.8, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      if (!reduced) {
        for (const p of pulses) {
          p.x += p.vx;
          p.y += p.vy;
          p.life -= 1;
          if (p.life <= 0 || p.x > w || p.y > h) {
            p.x = Math.floor((Math.random() * w) / step) * step + step / 2;
            p.y = Math.floor((Math.random() * h) / step) * step + step / 2;
            p.vx = Math.random() > 0.5 ? 1.6 : 0;
            p.vy = p.vx === 0 ? 1.6 : 0;
            p.life = 90 + Math.random() * 90;
          }
          const alpha = Math.min(1, p.life / 40) * 0.45;
          ctx.strokeStyle = `rgba(34, 199, 184, ${alpha})`;
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.moveTo(p.x - p.vx * 14, p.y - p.vy * 14);
          ctx.lineTo(p.x, p.y);
          ctx.stroke();
        }
        raf = requestAnimationFrame(draw);
      }
    }
    draw();
  }

  // ---- Hero word swap ----
  const swapEl = document.getElementById("swap-word");
  if (swapEl && !reduced) {
    const words = ["agents", "watchers", "scripts", "servers"];
    const glyphs = "abcdefghijklmnopqrstuvwxyz";
    let idx = 0;
    setInterval(() => {
      if (document.hidden) return;
      idx = (idx + 1) % words.length;
      const target = words[idx];
      const start = performance.now();
      const dur = 360;
      const tick = (now) => {
        const t = Math.min(1, (now - start) / dur);
        let out = "";
        for (let i = 0; i < target.length; i++) {
          if (t >= (i + 1) / target.length) out += target[i];
          else out += glyphs[(Math.random() * glyphs.length) | 0];
        }
        swapEl.textContent = out;
        if (t < 1) requestAnimationFrame(tick);
        else swapEl.textContent = target;
      };
      requestAnimationFrame(tick);
    }, 2600);
  }

  // ---- Interactive Live Mock ----
  const mockWin = document.getElementById("live-mock");
  if (mockWin && !reduced && matchMedia("(pointer: fine)").matches) {
    mockWin.addEventListener("pointermove", (e) => {
      const r = mockWin.getBoundingClientRect();
      const dx = (e.clientX - r.left) / r.width - 0.5;
      const dy = (e.clientY - r.top) / r.height - 0.5;
      mockWin.style.transform = `rotateY(${dx * 5}deg) rotateX(${-dy * 5}deg)`;
    });
    mockWin.addEventListener("pointerleave", () => {
      mockWin.style.transform = "";
    });
  }

  const foldCount = document.getElementById("fold-count");
  const simAlert = document.getElementById("sim-alert");
  let count = 6;
  if (simAlert && foldCount) {
    simAlert.addEventListener("click", () => {
      count += 1;
      foldCount.textContent = `×${count}`;
    });
  }

  const choicesBox = document.getElementById("mock-choices");
  const askState = document.getElementById("ask-state");
  const mockToast = document.getElementById("mock-toast");
  if (choicesBox && askState && mockToast) {
    choicesBox.addEventListener("click", (e) => {
      const btn = e.target.closest(".choice-btn");
      if (!btn) return;
      choicesBox.querySelectorAll(".choice-btn").forEach((b) => b.classList.remove("picked"));
      btn.classList.add("picked");
      askState.textContent = "Replied";
      askState.classList.add("done");
      mockToast.hidden = false;
      mockToast.textContent = `get_replies() received "${btn.dataset.choice}" in session-4091`;
    });
  }

  // ---- Feature card spotlight ----
  document.querySelectorAll(".fcard").forEach((card) => {
    card.addEventListener("pointermove", (e) => {
      const r = card.getBoundingClientRect();
      card.style.setProperty("--mx", `${e.clientX - r.left}px`);
      card.style.setProperty("--my", `${e.clientY - r.top}px`);
    });
  });

  // ---- Screenshot tabs ----
  const stageFrame = document.getElementById("stage-frame");
  const stageImg = document.getElementById("stage-img");
  const stageCap = document.getElementById("stage-cap");
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => {
        t.classList.remove("is-active");
        t.setAttribute("aria-selected", "false");
      });
      tab.classList.add("is-active");
      tab.setAttribute("aria-selected", "true");
      const kind = tab.dataset.kind;
      stageFrame.className = `stage-frame ${kind === "phone" ? "is-phone" : "is-web"}`;
      stageImg.src = `assets/shots/${tab.dataset.shot}`;
      stageImg.alt = tab.dataset.cap;
      if (kind === "phone") {
        stageImg.width = 448;
        stageImg.height = 1000;
      } else {
        stageImg.width = 2880;
        stageImg.height = 1800;
      }
      stageCap.textContent = tab.dataset.cap;
    });
  });

  // ---- Count-up stats ----
  const counters = document.querySelectorAll("[data-count]");
  if (counters.length && !reduced) {
    const obs = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        obs.unobserve(el);
        const end = Number(el.dataset.count);
        if (!end) { el.textContent = "0"; return; }
        const start = performance.now();
        const dur = 500;
        const step = (now) => {
          const p = Math.min(1, (now - start) / dur);
          el.textContent = String(Math.round(end * p));
          if (p < 1) requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      });
    }, { threshold: 0.4 });
    counters.forEach((c) => obs.observe(c));
  }

  // ---- Copy buttons (Clipboard API + textarea fallback for plain HTTP) ----
  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const text = btn.dataset.copy;
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      const prev = btn.textContent;
      btn.textContent = "Copied";
      setTimeout(() => { btn.textContent = prev; }, 1600);
    });
  });
})();
