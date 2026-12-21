(() => {
  const state = {
    datasets: [],
    activeId: null,
    activeDetail: null,
    activeSummary: null,
    activeAnomalies: null,
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(message, type = "info") {
    const container = $("#toast-container");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  async function api(path, options = {}) {
    const res = await fetch(path, options);
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const body = await res.json();
        detail = body.detail || detail;
      } catch (_) {}
      throw new Error(detail);
    }
    if (res.status === 204) return null;
    return res.json();
  }

  /* ---- Dataset Management ---- */
  async function refreshDatasets(selectId = null) {
    const data = await api("/api/v1/datasets");
    state.datasets = data.datasets || [];
    $("#dataset-count").textContent = String(state.datasets.length);
    renderDatasetList();

    if (selectId) {
      await selectDataset(selectId);
    } else if (state.activeId && state.datasets.some((d) => d.dataset_id === state.activeId)) {
      renderDatasetList();
    } else if (state.datasets.length > 0 && !state.activeId) {
      await selectDataset(state.datasets[0].dataset_id);
    } else if (state.datasets.length === 0) {
      state.activeId = null;
      $("#workspace").style.display = "none";
      $("#topbar-actions").style.display = "none";
      $("#welcome-panel").style.display = "block";
      $("#active-title").textContent = "欢迎使用 DataLens Studio";
      $("#active-subtitle").textContent = "上传 CSV / TSV / XLSX 文件或加载内置示例数据开始分析";
    }
  }

  function renderDatasetList() {
    const list = $("#dataset-list");
    if (state.datasets.length === 0) {
      list.innerHTML = `<div class="empty-hint">暂无数据集</div>`;
      return;
    }
    list.innerHTML = state.datasets
      .map(
        (d) => `
      <div class="dataset-item ${d.dataset_id === state.activeId ? "active" : ""}" data-id="${esc(d.dataset_id)}">
        <div class="ds-name" title="${esc(d.filename)}">${esc(d.filename)}</div>
        <div class="ds-meta">
          <span>${d.row_count} 行 × ${d.column_count} 列</span>
          <span>${esc(d.source_format.toUpperCase())}</span>
        </div>
      </div>`
      )
      .join("");
    list.querySelectorAll(".dataset-item").forEach((el) => {
      el.addEventListener("click", () => selectDataset(el.dataset.id));
    });
  }

  async function selectDataset(datasetId) {
    state.activeId = datasetId;
    state.activeAnomalies = null;
    renderDatasetList();

    const limit = Number($("#preview-limit").value || 25);
    try {
      const [detail, summary] = await Promise.all([
        api(`/api/v1/datasets/${datasetId}?limit=${limit}`),
        api(`/api/v1/datasets/${datasetId}/summary`),
      ]);
      state.activeDetail = detail;
      state.activeSummary = summary;

      $("#welcome-panel").style.display = "none";
      $("#workspace").style.display = "block";
      $("#topbar-actions").style.display = "flex";
      $("#active-title").textContent = detail.filename;
      $("#active-subtitle").textContent = `ID: ${detail.dataset_id} · 最近更新: ${new Date(detail.updated_at).toLocaleString()}`;
      $("#active-format").textContent = detail.source_format.toUpperCase();

      $("#kpi-rows").textContent = String(summary.row_count);
      $("#kpi-cols").textContent = String(summary.column_count);
      $("#kpi-dups").textContent = String(summary.duplicate_rows);
      $("#kpi-missing").textContent = `${summary.missing_pct}%`;

      renderSchemaTable(detail.columns);
      renderPreviewTable(detail.columns.map((c) => c.name), detail.preview);
      renderCleanControls(detail.columns);
      renderSummary(summary);
      renderAnomalyControls(detail.columns);
      $("#anomaly-results").style.display = "none";
      $("#clean-result-card").style.display = "none";
    } catch (err) {
      toast(`加载数据集失败: ${err.message}`, "error");
    }
  }

  async function uploadFile(file) {
    const form = new FormData();
    form.append("file", file);
    const sheet = $("#sheet-input").value.trim();
    const qs = sheet ? `?sheet=${encodeURIComponent(sheet)}` : "";
    try {
      const meta = await api(`/api/v1/datasets/upload${qs}`, { method: "POST", body: form });
      toast(`已上传 ${meta.filename}`, "success");
      await refreshDatasets(meta.dataset_id);
    } catch (err) {
      toast(`上传失败: ${err.message}`, "error");
    }
  }

  async function loadSample() {
    try {
      const meta = await api("/api/v1/datasets/load-sample", { method: "POST" });
      toast("已加载内置示例数据 sales_sample.csv", "success");
      await refreshDatasets(meta.dataset_id);
    } catch (err) {
      toast(`加载示例失败: ${err.message}`, "error");
    }
  }

  /* ---- Overview Rendering ---- */
  function renderSchemaTable(columns) {
    const tbody = $("#schema-table tbody");
    tbody.innerHTML = columns
      .map(
        (c) => `
      <tr>
        <td><code>${esc(c.name)}</code></td>
        <td><span class="badge badge-${esc(c.inferred_type)}">${esc(c.inferred_type)}</span></td>
        <td>${c.non_null_count}</td>
        <td>${c.null_count}</td>
        <td>${c.null_pct}%</td>
        <td>${c.unique_count}</td>
      </tr>`
      )
      .join("");
  }

  function renderPreviewTable(headers, rows) {
    const q = ($("#preview-search").value || "").trim().toLowerCase();
    const filtered = q
      ? rows.filter((r) => headers.some((h) => String(r[h] ?? "").toLowerCase().includes(q)))
      : rows;

    $("#preview-table thead").innerHTML = `<tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr>`;
    const tbody = $("#preview-table tbody");
    if (filtered.length === 0) {
      tbody.innerHTML = `<tr><td colspan="${headers.length}" class="cell-null">无匹配记录</td></tr>`;
      return;
    }
    tbody.innerHTML = filtered
      .map(
        (r) =>
          `<tr>${headers
            .map((h) => {
              const v = r[h];
              if (v === null || v === undefined || String(v).trim() === "") {
                return `<td class="cell-null">null</td>`;
              }
              return `<td>${esc(v)}</td>`;
            })
            .join("")}</tr>`
      )
      .join("");
  }

  /* ---- Clean ---- */
  function renderCleanControls(columns) {
    $("#drop-cols-container").innerHTML = columns
      .map(
        (c) => `
      <label class="chip-toggle">
        <input type="checkbox" class="drop-col-cb" value="${esc(c.name)}" />
        <span>${esc(c.name)}</span>
      </label>`
      )
      .join("");
  }

  async function runClean(e) {
    e.preventDefault();
    if (!state.activeId) return;
    const payload = {
      trim_whitespace: $("#opt-trim").checked,
      drop_empty_rows: $("#opt-empty").checked,
      drop_duplicates: $("#opt-dups").checked,
      save_as_new: $("#opt-save-new").checked,
      missing_strategy: $("#opt-missing").value,
      fill_value: $("#opt-missing").value === "fill_value" ? $("#opt-fill-value").value : null,
      columns_to_drop: $$(".drop-col-cb:checked").map((cb) => cb.value),
    };
    try {
      const report = await api(`/api/v1/datasets/${state.activeId}/clean`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      toast("数据清洗完成", "success");
      await refreshDatasets(report.dataset_id);
      const card = $("#clean-result-card");
      card.style.display = "block";
      $("#clean-result-body").innerHTML = `
        <div class="delta-grid">
          <div class="delta-box"><div class="k">行数变化</div><div class="v">${report.rows_before} → ${report.rows_after}</div></div>
          <div class="delta-box"><div class="k">列数变化</div><div class="v">${report.columns_before} → ${report.columns_after}</div></div>
          <div class="delta-box"><div class="k">去空白单元格</div><div class="v">${report.whitespace_trimmed_cells}</div></div>
          <div class="delta-box"><div class="k">删除空行</div><div class="v">${report.empty_rows_removed}</div></div>
          <div class="delta-box"><div class="k">删除重复行</div><div class="v">${report.duplicates_removed}</div></div>
          <div class="delta-box"><div class="k">填充缺失值</div><div class="v">${report.missing_values_filled}</div></div>
        </div>
        <p class="muted small" style="margin-top:10px;">
          目标数据集 ID：<code>${esc(report.dataset_id)}</code>（${report.saved_as_new ? "已另存为新数据集" : "已覆盖原数据集"}）
        </p>`;
    } catch (err) {
      toast(`清洗失败: ${err.message}`, "error");
    }
  }

  /* ---- Summary & SVG Charts ---- */
  function boxPlotSvg(n) {
    if (n.min === null || n.max === null || n.min === n.max) return "";
    const w = 320, h = 52, pad = 18;
    const span = n.max - n.min;
    const x = (v) => pad + ((v - n.min) / span) * (w - pad * 2);
    const xMin = x(n.min), xQ1 = x(n.q1), xMed = x(n.median), xQ3 = x(n.q3), xMax = x(n.max);
    return `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" role="img" aria-label="box plot">
      <line x1="${xMin}" y1="22" x2="${xMax}" y2="22" stroke="#94a3b8" stroke-width="2" />
      <line x1="${xMin}" y1="14" x2="${xMin}" y2="30" stroke="#64748b" stroke-width="2" />
      <line x1="${xMax}" y1="14" x2="${xMax}" y2="30" stroke="#64748b" stroke-width="2" />
      <rect x="${xQ1}" y="12" width="${Math.max(2, xQ3 - xQ1)}" height="20" rx="3" fill="#dbeafe" stroke="#2563eb" stroke-width="1.5" />
      <line x1="${xMed}" y1="12" x2="${xMed}" y2="32" stroke="#1d4ed8" stroke-width="2.5" />
      <text x="${pad}" y="46" font-size="10" fill="#64748b">${n.min}</text>
      <text x="${w / 2}" y="46" font-size="10" fill="#1d4ed8" text-anchor="middle">中位数 ${n.median}</text>
      <text x="${w - pad}" y="46" font-size="10" fill="#64748b" text-anchor="end">${n.max}</text>
    </svg>`;
  }

  function barChartSvg(topValues) {
    if (!topValues || topValues.length === 0) return "";
    const maxCount = Math.max(...topValues.map((v) => v.count), 1);
    const maxLabelLen = Math.max(...topValues.map((v) => Math.min(v.value.length, 22)), 6);
    const labelW = Math.min(155, Math.max(92, maxLabelLen * 7.2 + 10));
    const rowH = 22, w = 360, countW = 68, h = topValues.length * rowH + 6;
    const barMaxW = Math.max(80, w - labelW - countW);
    const bars = topValues
      .map((item, i) => {
        const y = i * rowH + 4;
        const bw = Math.max(4, (item.count / maxCount) * barMaxW);
        const label = item.value.length > 22 ? item.value.slice(0, 21) + "…" : item.value;
        return `
          <text x="0" y="${y + 13}" font-size="11" fill="#334155"><title>${esc(item.value)}</title>${esc(label)}</text>
          <rect x="${labelW}" y="${y + 2}" width="${bw}" height="14" rx="3" fill="#6366f1" />
          <text x="${labelW + bw + 6}" y="${y + 13}" font-size="10" fill="#64748b">${item.count} (${item.pct}%)</text>`;
      })
      .join("");
    return `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">${bars}</svg>`;
  }

  function renderHeatmap(corr) {
    const card = $("#corr-card");
    if (!corr || corr.columns.length < 2) {
      card.style.display = "none";
      return;
    }
    card.style.display = "block";
    const cols = corr.columns;
    const color = (v) => {
      if (v === null || v === undefined) return "#f1f5f9";
      const alpha = Math.min(0.92, Math.abs(v) * 0.85 + 0.08);
      return v >= 0 ? `rgba(37, 99, 235, ${alpha.toFixed(2)})` : `rgba(220, 38, 38, ${alpha.toFixed(2)})`;
    };
    const header = `<tr><th></th>${cols.map((c) => `<th><code>${esc(c)}</code></th>`).join("")}</tr>`;
    const body = corr.matrix
      .map(
        (row, i) =>
          `<tr><th><code>${esc(cols[i])}</code></th>${row
            .map((v) => {
              const txtColor = v !== null && Math.abs(v) > 0.55 ? "#fff" : "#0f172a";
              return `<td style="background:${color(v)};color:${txtColor};text-align:center;font-weight:600;">${v === null ? "-" : v.toFixed(2)}</td>`;
            })
            .join("")}</tr>`
      )
      .join("");
    $("#corr-heatmap").innerHTML = `<table><thead>${header}</thead><tbody>${body}</tbody></table>`;
  }

  function renderSummary(summary) {
    const grid = $("#summary-columns-grid");
    grid.innerHTML = summary.columns
      .map((col) => {
        if (col.numeric) {
          const n = col.numeric;
          return `
          <div class="stat-card">
            <div class="stat-card-head">
              <strong><code>${esc(col.name)}</code></strong>
              <span class="badge badge-numeric">numeric</span>
            </div>
            <div class="stat-kv">
              <div><span>均值</span><strong>${n.mean ?? "-"}</strong></div>
              <div><span>中位数</span><strong>${n.median ?? "-"}</strong></div>
              <div><span>标准差</span><strong>${n.std ?? "-"}</strong></div>
              <div><span>Q1 / Q3</span><strong>${n.q1 ?? "-"} / ${n.q3 ?? "-"}</strong></div>
              <div><span>P95</span><strong>${n.p95 ?? "-"}</strong></div>
              <div><span>缺失</span><strong>${n.missing} (${n.missing_pct}%)</strong></div>
            </div>
            ${boxPlotSvg(n)}
          </div>`;
        }
        const c = col.categorical || { count: 0, missing: 0, missing_pct: 0, unique: 0, top_values: [] };
        return `
        <div class="stat-card">
          <div class="stat-card-head">
            <strong><code>${esc(col.name)}</code></strong>
            <span class="badge badge-${esc(col.inferred_type)}">${esc(col.inferred_type)}</span>
          </div>
          <div class="stat-kv">
            <div><span>唯一值</span><strong>${c.unique}</strong></div>
            <div><span>平均长度</span><strong>${c.avg_length ?? "-"}</strong></div>
            <div><span>缺失</span><strong>${c.missing} (${c.missing_pct}%)</strong></div>
          </div>
          ${barChartSvg(c.top_values)}
        </div>`;
      })
      .join("");
    renderHeatmap(summary.correlations);
  }

  /* ---- Anomalies ---- */
  function renderAnomalyControls(columns) {
    const sel = $("#anom-column");
    const numericCols = columns.filter((c) => c.inferred_type === "numeric");
    sel.innerHTML =
      `<option value="">全部数值列</option>` +
      numericCols.map((c) => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join("");
  }

  async function runAnomalyDetection(e) {
    e.preventDefault();
    if (!state.activeId) return;
    const method = $("#anom-method").value;
    const threshRaw = $("#anom-threshold").value.trim();
    const col = $("#anom-column").value;
    const payload = {
      method,
      threshold: threshRaw ? Number(threshRaw) : null,
      columns: col ? [col] : null,
    };
    try {
      const data = await api(`/api/v1/datasets/${state.activeId}/anomalies`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      state.activeAnomalies = data;
      renderAnomalies(data);
    } catch (err) {
      toast(`异常检测失败: ${err.message}`, "error");
    }
  }

  async function renderAnomalies(data) {
    $("#anomaly-results").style.display = "block";
    $("#anomaly-badge").textContent = `共检出 ${data.total_anomalies} 个异常（涉及 ${data.anomalous_row_count} 行）`;

    $("#anomaly-summary-grid").innerHTML = data.column_summaries
      .map(
        (s) => `
      <div class="bound-card ${s.anomaly_count > 0 ? "has-anom" : ""}">
        <div class="bound-title"><code>${esc(s.column)}</code></div>
        <div class="bound-meta">下界: ${s.lower_bound ?? "-"} · 上界: ${s.upper_bound ?? "-"}</div>
        <div class="bound-meta">异常数: <strong>${s.anomaly_count}</strong> (${s.anomaly_pct}%)</div>
      </div>`
      )
      .join("");

    const tbody = $("#anomaly-table tbody");
    if (data.anomalies.length === 0) {
      tbody.innerHTML = `<tr><td colspan="5" class="cell-null">未检测到异常值</td></tr>`;
    } else {
      tbody.innerHTML = data.anomalies
        .map(
          (rec) => `
        <tr>
          <td>${rec.row_index}</td>
          <td><code>${esc(rec.column)}</code></td>
          <td><strong>${rec.value}</strong></td>
          <td>${rec.score}</td>
          <td>${esc(rec.reason)}</td>
        </tr>`
        )
        .join("");
    }

    // Scatter plot for the first column with anomalies (or selected column)
    const chartCard = $("#anomaly-chart-card");
    const targetCol =
      $("#anom-column").value ||
      (data.column_summaries.find((s) => s.anomaly_count > 0) || data.column_summaries[0])?.column;
    if (!targetCol) {
      chartCard.style.display = "none";
      return;
    }

    const detail = await api(`/api/v1/datasets/${state.activeId}?limit=200`);
    const points = detail.preview
      .map((row, idx) => ({ idx, val: parseFloat(String(row[targetCol] ?? "").replace(/,/g, "")) }))
      .filter((p) => Number.isFinite(p.val));
    if (points.length < 2) {
      chartCard.style.display = "none";
      return;
    }

    const anomIdx = new Set(data.anomalies.filter((a) => a.column === targetCol).map((a) => a.row_index));
    const colSum = data.column_summaries.find((s) => s.column === targetCol);
    const w = 720, h = 210, padL = 56, padR = 20, padT = 18, padB = 28;
    const minV = Math.min(...points.map((p) => p.val));
    const maxV = Math.max(...points.map((p) => p.val));
    const spanV = maxV - minV || 1;
    const x = (i) => padL + (i / Math.max(points.length - 1, 1)) * (w - padL - padR);
    const y = (v) => padT + (1 - (v - minV) / spanV) * (h - padT - padB);

    let boundLines = "";
    if (colSum && colSum.upper_bound !== null && colSum.upper_bound >= minV && colSum.upper_bound <= maxV) {
      const yy = y(colSum.upper_bound);
      boundLines += `<line x1="${padL}" y1="${yy}" x2="${w - padR}" y2="${yy}" stroke="#f59e0b" stroke-dasharray="4 4" />`;
    }
    if (colSum && colSum.lower_bound !== null && colSum.lower_bound >= minV && colSum.lower_bound <= maxV) {
      const yy = y(colSum.lower_bound);
      boundLines += `<line x1="${padL}" y1="${yy}" x2="${w - padR}" y2="${yy}" stroke="#f59e0b" stroke-dasharray="4 4" />`;
    }

    const circles = points
      .map((p, i) => {
        const isAnom = anomIdx.has(p.idx);
        return `<circle cx="${x(i).toFixed(1)}" cy="${y(p.val).toFixed(1)}" r="${isAnom ? 5.5 : 3.5}" fill="${
          isAnom ? "#dc2626" : "#2563eb"
        }" opacity="${isAnom ? 0.95 : 0.7}"><title>行 ${p.idx}: ${p.val}${isAnom ? " (异常)" : ""}</title></circle>`;
      })
      .join("");

    chartCard.style.display = "block";
    $("#anomaly-chart-title").textContent = `异常点分布图 — ${targetCol}（前 ${points.length} 条）`;
    $("#anomaly-chart").innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="#cbd5e1" />
        <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="#cbd5e1" />
        ${boundLines}
        ${circles}
        <text x="${padL - 8}" y="${padT + 4}" font-size="10" fill="#64748b" text-anchor="end">${maxV.toFixed(1)}</text>
        <text x="${padL - 8}" y="${h - padB + 4}" font-size="10" fill="#64748b" text-anchor="end">${minV.toFixed(1)}</text>
        <text x="${w / 2}" y="${h - 6}" font-size="10" fill="#64748b" text-anchor="middle">样本序号</text>
      </svg>`;
  }

  /* ---- Event Bindings ---- */
  function bindEvents() {
    // Tabs
    $$(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$(".tab").forEach((t) => t.classList.remove("active"));
        $$(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`#panel-${btn.dataset.tab}`).classList.add("active");
      });
    });

    // File upload & drag/drop
    const fileInput = $("#file-input");
    fileInput.addEventListener("change", () => {
      if (fileInput.files[0]) {
        uploadFile(fileInput.files[0]);
        fileInput.value = "";
      }
    });

    const dz = $("#dropzone");
    dz.addEventListener("dragover", (e) => {
      e.preventDefault();
      dz.classList.add("dragover");
    });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      if (e.dataTransfer.files[0]) uploadFile(e.dataTransfer.files[0]);
    });

    $("#btn-load-sample").addEventListener("click", loadSample);
    $("#btn-welcome-sample").addEventListener("click", loadSample);

    $("#btn-delete-active").addEventListener("click", async () => {
      if (!state.activeId) return;
      try {
        await api(`/api/v1/datasets/${state.activeId}`, { method: "DELETE" });
        toast("已删除数据集", "success");
        state.activeId = null;
        await refreshDatasets();
      } catch (err) {
        toast(`删除失败: ${err.message}`, "error");
      }
    });

    $("#preview-search").addEventListener("input", () => {
      if (state.activeDetail) {
        renderPreviewTable(
          state.activeDetail.columns.map((c) => c.name),
          state.activeDetail.preview
        );
      }
    });

    $("#preview-limit").addEventListener("change", () => {
      if (state.activeId) selectDataset(state.activeId);
    });

    $("#opt-missing").addEventListener("change", (e) => {
      $("#fill-value-group").style.display = e.target.value === "fill_value" ? "flex" : "none";
    });

    $("#clean-form").addEventListener("submit", runClean);
    $("#anomaly-form").addEventListener("submit", runAnomalyDetection);

    $$("[data-export]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!state.activeId) return;
        const fmt = btn.dataset.export;
        const inc = $("#export-include-anomalies").checked;
        const method = $("#export-anomaly-method").value;
        const url = `/api/v1/datasets/${state.activeId}/export?format=${fmt}&include_anomalies=${inc}&anomaly_method=${method}`;
        window.open(url, "_blank");
      });
    });
  }

  bindEvents();
  refreshDatasets().catch((err) => toast(`初始化失败: ${err.message}`, "error"));
})();
