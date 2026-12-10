/* WattWise AI — front-end helpers: theme, charts, AI chat, what-if simulator, AI report. */
(function () {
  "use strict";

  // ---------- theme & mobile menu ----------
  const root = document.documentElement;
  const saved = localStorage.getItem("ww-theme");
  if (saved) root.dataset.theme = saved;
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-action]");
    if (!t) return;
    if (t.dataset.action === "theme") {
      const next = root.dataset.theme === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      localStorage.setItem("ww-theme", next);
      location.reload(); // redraw charts with the new colours
    }
    if (t.dataset.action === "menu") document.querySelector(".sidebar")?.classList.toggle("open");
    if (t.dataset.action === "print") window.print();
  });

  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";
  const currency = document.querySelector('meta[name="currency"]')?.content || "₹";
  const css = (name) => getComputedStyle(root).getPropertyValue(name).trim();
  const fmt = (v, d = 0) => (v == null ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d }));
  const money = (v) => (v == null ? "—" : currency + fmt(v));

  async function postJSON(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({ error: "Unexpected server response." }));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  function markdown(text) {
    if (window.marked && window.DOMPurify) {
      return DOMPurify.sanitize(marked.parse(text || "", { breaks: true }));
    }
    const div = document.createElement("div");
    div.textContent = text || "";
    return div.innerHTML.replace(/\n/g, "<br>");
  }

  // ---------- charts ----------
  const PALETTE = ["#10b981", "#f59e0b", "#3b82f6", "#ef4444", "#8b5cf6", "#14b8a6", "#ec4899", "#84cc16", "#64748b", "#0ea5e9"];
  function chartDefaults() {
    if (!window.Chart) return false;
    Chart.defaults.font.family = "Inter, system-ui, sans-serif";
    Chart.defaults.color = css("--muted");
    Chart.defaults.borderColor = css("--border");
    Chart.defaults.plugins.legend.labels.boxWidth = 12;
    Chart.defaults.maintainAspectRatio = false;
    return true;
  }

  const charts = {
    line(el, labels, datasets, opts = {}) {
      return new Chart(el, {
        type: "line",
        data: { labels, datasets: datasets.map((d, i) => ({
          tension: 0.35, borderWidth: 2.5, pointRadius: 3, fill: d.fill ?? false,
          borderColor: d.color || PALETTE[i], backgroundColor: (d.color || PALETTE[i]) + "22", ...d })) },
        options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { display: datasets.length > 1 } },
          scales: { y: { beginAtZero: true, title: { display: !!opts.y, text: opts.y } } }, ...opts.extra },
      });
    },
    bar(el, labels, values, opts = {}) {
      return new Chart(el, {
        type: "bar",
        data: { labels, datasets: [{ data: values, label: opts.label || "kWh", borderRadius: 6,
          backgroundColor: opts.colors || values.map((_, i) => PALETTE[i % PALETTE.length]) }] },
        options: { indexAxis: opts.horizontal ? "y" : "x", plugins: { legend: { display: false } },
          scales: { [opts.horizontal ? "x" : "y"]: { beginAtZero: true } } },
      });
    },
    doughnut(el, labels, values) {
      return new Chart(el, {
        type: "doughnut",
        data: { labels, datasets: [{ data: values, backgroundColor: PALETTE, borderWidth: 2, borderColor: css("--surface") }] },
        options: { cutout: "62%", plugins: { legend: { position: "right" } } },
      });
    },
    combo(el, labels, bars, line, opts = {}) {
      return new Chart(el, {
        data: { labels, datasets: [
          { type: "bar", label: opts.barLabel || "kWh", data: bars, backgroundColor: "#10b98199", borderRadius: 6, yAxisID: "y" },
          { type: "line", label: opts.lineLabel, data: line, borderColor: "#f59e0b", backgroundColor: "#f59e0b", tension: .35, yAxisID: "y1", pointRadius: 3 },
        ] },
        options: { interaction: { mode: "index", intersect: false },
          scales: { y: { beginAtZero: true, position: "left" }, y1: { beginAtZero: true, position: "right", grid: { drawOnChartArea: false } } } },
      });
    },
  };

  // Heatmap colour: green (low) -> amber -> red (high)
  function heat(value, max) {
    const t = max > 0 ? Math.min(value / max, 1) : 0;
    const hue = 150 - t * 150;
    return `hsl(${hue}, 75%, ${88 - t * 28}%)`;
  }

  // ---------- AI chat ----------
  function initChat(box) {
    const log = box.querySelector(".chat-log");
    const form = box.querySelector("form");
    const input = form.querySelector("textarea");
    const send = form.querySelector("button");
    const url = box.dataset.url;

    log.querySelectorAll(".msg.assistant .md").forEach((el) => { el.innerHTML = markdown(el.textContent); });
    log.scrollTop = log.scrollHeight;

    function add(role, html, extra) {
      document.querySelector(".chat-empty")?.remove();
      const div = document.createElement("div");
      div.className = `msg ${role}`;
      if (role === "user") div.textContent = html; else div.innerHTML = html;
      if (extra) div.appendChild(extra);
      log.appendChild(div);
      log.scrollTop = log.scrollHeight;
      return div;
    }

    async function ask(text) {
      text = text.trim();
      if (!text) return;
      add("user", text);
      input.value = "";
      send.disabled = true;
      const typing = add("assistant", '<span class="typing"><span></span><span></span><span></span></span> <small>Analysing your data…</small>');
      try {
        const data = await postJSON(url, { message: text });
        typing.innerHTML = markdown(data.answer);
        if (data.tools?.length) {
          const tools = document.createElement("div");
          tools.className = "tools";
          tools.innerHTML = data.tools.map((t) => `<span class="badge ai">⚙ ${t.replace(/_/g, " ")}</span>`).join("");
          typing.appendChild(tools);
        }
        if (data.note) {
          const note = document.createElement("div");
          note.className = "note";
          note.textContent = data.note;
          typing.appendChild(note);
        }
      } catch (err) {
        typing.innerHTML = `<span class="up">⚠ ${err.message}</span>`;
      } finally {
        send.disabled = false;
        input.focus();
        log.scrollTop = log.scrollHeight;
      }
    }

    form.addEventListener("submit", (e) => { e.preventDefault(); ask(input.value); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(input.value); }
    });
    document.querySelectorAll(".suggestion").forEach((b) => b.addEventListener("click", () => ask(b.textContent)));
    document.querySelector("[data-clear-chat]")?.addEventListener("click", async (e) => {
      if (!confirm("Clear this conversation?")) return;
      await postJSON(e.currentTarget.dataset.clearChat);
      location.reload();
    });
  }

  // ---------- what-if simulator ----------
  function initWhatIf(panel) {
    const url = panel.dataset.url;
    const rows = [...panel.querySelectorAll(".slider-row[data-device]")];
    const out = document.getElementById("whatif-result");
    let timer;

    function collect() {
      const changes = rows.map((r) => {
        const hours = r.querySelector('input[name="hours"]');
        const watts = r.querySelector('select[name="watts"]');
        const c = { device_id: Number(r.dataset.device) };
        if (Number(hours.value) !== Number(hours.dataset.orig)) c.hours = Number(hours.value);
        if (watts && watts.value) c.watts = Number(watts.value);
        return c;
      }).filter((c) => c.hours != null || c.watts != null);
      return {
        changes,
        ac_setpoint_up: Number(document.getElementById("ac-up")?.value || 0),
        peak_shave_percent: Number(document.getElementById("peak-shave")?.value || 0),
      };
    }

    async function run() {
      try {
        const r = await postJSON(url, collect());
        out.querySelector("[data-k=monthly]").textContent = money(r.monthly_saving);
        out.querySelector("[data-k=yearly]").textContent = money(r.yearly_saving);
        out.querySelector("[data-k=units]").textContent = `${fmt(r.units_before)} → ${fmt(r.units_after)} kWh`;
        out.querySelector("[data-k=bill]").textContent = `${money(r.bill_before)} → ${money(r.bill_after)}`;
        out.querySelector("[data-k=co2]").textContent = `${fmt(r.co2_kg_year)} kg CO₂ / year`;
        const pct = r.bill_before ? (r.monthly_saving / r.bill_before) * 100 : 0;
        out.querySelector("[data-k=pct]").textContent = `${fmt(pct, 1)}% lower bill`;
        out.querySelector("[data-k=monthly]").classList.toggle("up", r.monthly_saving < 0);
      } catch (err) {
        out.querySelector("[data-k=pct]").textContent = err.message;
      }
    }

    panel.addEventListener("input", (e) => {
      const row = e.target.closest(".slider-row");
      const label = row?.querySelector("output");
      if (label && e.target.type === "range") label.textContent = e.target.value + (e.target.dataset.unit || "");
      clearTimeout(timer);
      timer = setTimeout(run, 150);
    });
    panel.querySelector("[data-reset]")?.addEventListener("click", () => {
      panel.querySelectorAll('input[type="range"]').forEach((i) => {
        i.value = i.dataset.orig;
        const o = i.closest(".slider-row")?.querySelector("output");
        if (o) o.textContent = i.value + (i.dataset.unit || "");
      });
      panel.querySelectorAll("select").forEach((s) => { s.value = ""; });
      run();
    });
    run();
  }

  // ---------- AI report summary ----------
  function initReport(box) {
    const btn = box.querySelector("button");
    const body = box.querySelector(".summary-body");
    async function load() {
      btn.disabled = true;
      body.innerHTML = '<span class="typing"><span></span><span></span><span></span></span> <span class="muted">WattWise AI is writing your summary…</span>';
      try {
        const data = await postJSON(box.dataset.url);
        body.innerHTML = markdown(data.summary);
        box.querySelector(".mode").textContent = data.mode === "ai" ? "Written by WattWise AI" : "Generated by offline analyst";
      } catch (err) {
        body.innerHTML = `<span class="up">⚠ ${err.message}</span>`;
      } finally { btn.disabled = false; }
    }
    btn.addEventListener("click", load);
    load();
  }

  window.WW = { charts, heat, fmt, money, chartDefaults, PALETTE };

  document.addEventListener("DOMContentLoaded", () => {
    chartDefaults();
    document.querySelectorAll("[data-chat]").forEach(initChat);
    document.querySelectorAll("[data-whatif]").forEach(initWhatIf);
    document.querySelectorAll("[data-report-summary]").forEach(initReport);
    document.querySelectorAll("[data-heat]").forEach((el) => {
      el.style.background = heat(Number(el.dataset.heat), Number(el.dataset.max));
    });
    document.querySelectorAll("form[data-confirm]").forEach((f) => f.addEventListener("submit", (e) => {
      if (!confirm(f.dataset.confirm)) e.preventDefault();
    }));
  });
})();
