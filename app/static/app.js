(() => {
  const state = {
    datasets: [],
    activeId: null,
    activeDetail: null,
    activeSummary: null,
    activeAnomalies: null,
    previewOffset: 0,
    previewSortBy: null,
    previewSortDir: "asc",
    searchTimer: null,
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

  async function fetchPreviewPage() {
    if (!state.activeId) return null;
    const limit = Number($("#preview-limit").value || 25);
    const search = ($("#preview-search").value || "").trim();
    const params = new URLSearchParams({
      offset: String(state.previewOffset),
      limit: String(limit),
    });
    if (search) params.set("search", search);
    if (state.previewSortBy) {
      params.set("sort_by", state.previewSortBy);
      params.set("sort_dir", state.previewSortDir);
    }
    const detail = await api(`/api/v1/datasets/${state.activeId}?${params.toString()}`);
    state.activeDetail = detail;
    renderPreviewTable(detail.columns.map((c) => c.name), detail);
    return detail;
  }

  async function selectDataset(datasetId) {
    state.activeId = datasetId;
    state.activeAnomalies = null;
    state.previewOffset = 0;
    state.previewSortBy = null;
    state.previewSortDir = "asc";
    $("#preview-search").value = "";
    renderDatasetList();

    try {
      const [detail, summary] = await Promise.all([
        fetchPreviewPage(),
        api(`/api/v1/datasets/${datasetId}/summary`),
      ]);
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
      renderCleanControls(detail.columns);
      renderCleaningHistory(detail.cleaning_history || []);
      renderSummary(summary);
      renderExploreControls(detail.columns);
      renderAnomalyControls(detail.columns);

      $("#anomaly-results").style.display = "none";
      $("#clean-result-card").style.display = "none";
      $("#groupby-result").style.display = "none";
      $("#timeseries-result").style.display = "none";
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

  function renderPreviewTable(headers, detail) {
    const rows = detail.preview || [];
    const total = detail.total_filtered ?? rows.length;
    const limit = detail.limit || 25;
    const offset = detail.offset || 0;
    const totalPages = Math.max(1, Math.ceil(total / limit));
    const currentPage = Math.floor(offset / limit) + 1;

    $("#preview-total-label").textContent = `(共 ${total} 条匹配)`;
    $("#page-indicator").textContent = `第 ${currentPage} / ${totalPages} 页`;
    $("#btn-prev-page").disabled = offset <= 0;
    $("#btn-next-page").disabled = offset + limit >= total;

    $("#preview-table thead").innerHTML = `<tr>${headers
      .map((h) => {
        const arrow =
          state.previewSortBy === h ? (state.previewSortDir === "asc" ? " ▲" : " ▼") : "";
        return `<th class="sortable" data-col="${esc(h)}">${esc(h)}${arrow}</th>`;
      })
      .join("")}</tr>`;

    $("#preview-table thead th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const col = th.dataset.col;
        if (state.previewSortBy === col) {
          state.previewSortDir = state.previewSortDir === "asc" ? "desc" : "asc";
        } else {
          state.previewSortBy = col;
          state.previewSortDir = "asc";
        }
        state.previewOffset = 0;
        fetchPreviewPage().catch((err) => toast(`排序失败: ${err.message}`, "error"));
      });
    });

    const tbody = $("#preview-table tbody");
    if (rows.length === 0) {
      tbody.innerHTML = `<tr><td colspan="${headers.length}" class="cell-null">无匹配记录</td></tr>`;
      return;
    }
    tbody.innerHTML = rows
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

  /* ---- Clean & History ---- */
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

  function renderCleaningHistory(history) {
    const card = $("#clean-history-card");
    const list = $("#clean-history-list");
    if (!history || history.length === 0) {
      card.style.display = "none";
      return;
    }
    card.style.display = "block";
    list.innerHTML = history
      .slice()
      .reverse()
      .map((item, idx) => {
        const stepNo = history.length - idx;
        const opt = item.options || {};
        return `
        <div class="history-item">
          <strong>第 ${stepNo} 次清洗</strong> · 行数 ${item.rows_before} → ${item.rows_after} · 缺失策略：<code>${esc(opt.missing_strategy || "keep")}</code>
          <div class="muted small">
            去空白 ${item.whitespace_trimmed_cells || 0} ｜ 删空行 ${item.empty_rows_removed || 0} ｜ 删重复 ${item.duplicates_removed || 0} ｜ 填缺失 ${item.missing_values_filled || 0} ｜ 异常值处理 ${item.outliers_handled || 0}
          </div>
        </div>`;
      })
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
      outlier_action: $("#opt-outlier-action").value,
      outlier_method: $("#opt-outlier-method").value,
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
          <div class="delta-box"><div class="k">处理异常值</div><div class="v">${report.outliers_handled || 0}</div></div>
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

  /* ---- Explore (Group By & Timeseries) ---- */
  function renderExploreControls(columns) {
    const catCols = columns.filter((c) => c.inferred_type === "categorical" || c.inferred_type === "boolean");
    const numCols = columns.filter((c) => c.inferred_type === "numeric");
    const dtCols = columns.filter((c) => c.inferred_type === "datetime");

    const gbList = catCols.length ? catCols : columns;
    $("#gb-col").innerHTML = gbList.map((c) => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join("");
    $("#gb-metric").innerHTML = numCols.map((c) => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join("");

    const tsDateList = dtCols.length ? dtCols : columns;
    $("#ts-date").innerHTML = tsDateList.map((c) => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join("");
    $("#ts-metric").innerHTML = numCols.map((c) => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join("");
  }

  async function runGroupBy(e) {
    e.preventDefault();
    if (!state.activeId) return;
    const payload = {
      group_by: $("#gb-col").value,
      metric_column: $("#gb-metric").value,
      agg: $("#gb-agg").value,
      limit: 20,
    };
    try {
      const data = await api(`/api/v1/datasets/${state.activeId}/groupby`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      $("#groupby-result").style.display = "block";
      const maxVal = Math.max(...data.buckets.map((b) => Math.abs(b.value)), 1);
      const rowH = 26, w = 680, labelW = 150, countW = 120;
      const barMaxW = w - labelW - countW;
      const h = Math.max(40, data.buckets.length * rowH + 10);
      const bars = data.buckets
        .map((b, i) => {
          const y = i * rowH + 6;
          const bw = Math.max(4, (Math.abs(b.value) / maxVal) * barMaxW);
          const lbl = b.group.length > 20 ? b.group.slice(0, 19) + "…" : b.group;
          return `
            <text x="0" y="${y + 15}" font-size="12" fill="#334155"><title>${esc(b.group)}</title>${esc(lbl)}</text>
            <rect x="${labelW}" y="${y + 3}" width="${bw}" height="16" rx="4" fill="#2563eb" />
            <text x="${labelW + bw + 8}" y="${y + 15}" font-size="11" fill="#475569">${b.value} (${b.row_count} 行)</text>`;
        })
        .join("");
      $("#groupby-chart").innerHTML = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">${bars}</svg>`;
      $("#groupby-table tbody").innerHTML = data.buckets
        .map(
          (b) => `<tr><td>${esc(b.group)}</td><td><strong>${b.value}</strong></td><td>${b.row_count}</td><td>${b.pct_of_total ? b.pct_of_total + "%" : "-"}</td></tr>`
        )
        .join("");
    } catch (err) {
      toast(`分组分析失败: ${err.message}`, "error");
    }
  }

  async function runTimeseries(e) {
    e.preventDefault();
    if (!state.activeId) return;
    const payload = {
      date_column: $("#ts-date").value,
      metric_column: $("#ts-metric").value,
      granularity: $("#ts-granularity").value,
      agg: $("#ts-agg").value,
    };
    try {
      const data = await api(`/api/v1/datasets/${state.activeId}/timeseries`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      $("#timeseries-result").style.display = "block";
      const pts = data.points || [];
      if (pts.length === 0) {
        $("#timeseries-chart").innerHTML = `<div class="muted small">未解析到有效日期数据，请确认选择的日期列。</div>`;
        return;
      }
      const w = 720, h = 220, padL = 62, padR = 20, padT = 18, padB = 34;
      const minV = Math.min(...pts.map((p) => p.value));
      const maxV = Math.max(...pts.map((p) => p.value));
      const spanV = maxV - minV || 1;
      const x = (i) => padL + (i / Math.max(pts.length - 1, 1)) * (w - padL - padR);
      const y = (v) => padT + (1 - (v - minV) / spanV) * (h - padT - padB);
      const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
      const areaD = `${pathD} L${x(pts.length - 1).toFixed(1)},${(h - padB).toFixed(1)} L${padL},${(h - padB).toFixed(1)} Z`;
      const dots = pts
        .map(
          (p, i) =>
            `<circle cx="${x(i).toFixed(1)}" cy="${y(p.value).toFixed(1)}" r="3.5" fill="#2563eb"><title>${esc(p.period)}: ${p.value} (${p.row_count} 行)</title></circle>`
        )
        .join("");
      const firstLbl = pts[0].period;
      const lastLbl = pts[pts.length - 1].period;
      $("#timeseries-chart").innerHTML = `
        <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">
          <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="#cbd5e1" />
          <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="#cbd5e1" />
          <path d="${areaD}" fill="rgba(37, 99, 235, 0.10)" />
          <path d="${pathD}" fill="none" stroke="#2563eb" stroke-width="2" />
          ${dots}
          <text x="${padL - 8}" y="${padT + 4}" font-size="10" fill="#64748b" text-anchor="end">${maxV.toFixed(1)}</text>
          <text x="${padL - 8}" y="${h - padB + 4}" font-size="10" fill="#64748b" text-anchor="end">${minV.toFixed(1)}</text>
          <text x="${padL}" y="${h - 10}" font-size="10" fill="#64748b">${esc(firstLbl)}</text>
          <text x="${w - padR}" y="${h - 10}" font-size="10" fill="#64748b" text-anchor="end">${esc(lastLbl)}</text>
        </svg>`;
    } catch (err) {
      toast(`趋势图绘制失败: ${err.message}`, "error");
    }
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

    const chartCard = $("#anomaly-chart-card");
    const targetCol =
      $("#anom-column").value ||
      (data.column_summaries.find((s) => s.anomaly_count > 0) || data.column_summaries[0])?.column;
    if (!targetCol) {
      chartCard.style.display = "none";
      return;
    }

    const detail = await api(`/api/v1/datasets/${state.activeId}?limit=500`);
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
    $$(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$(".tab").forEach((t) => t.classList.remove("active"));
        $$(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`#panel-${btn.dataset.tab}`).classList.add("active");
      });
    });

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
      clearTimeout(state.searchTimer);
      state.searchTimer = setTimeout(() => {
        state.previewOffset = 0;
        fetchPreviewPage().catch((err) => toast(`检索失败: ${err.message}`, "error"));
      }, 220);
    });

    $("#preview-limit").addEventListener("change", () => {
      state.previewOffset = 0;
      fetchPreviewPage().catch((err) => toast(`加载失败: ${err.message}`, "error"));
    });

    $("#btn-prev-page").addEventListener("click", () => {
      const limit = Number($("#preview-limit").value || 25);
      state.previewOffset = Math.max(0, state.previewOffset - limit);
      fetchPreviewPage().catch((err) => toast(`翻页失败: ${err.message}`, "error"));
    });

    $("#btn-next-page").addEventListener("click", () => {
      const limit = Number($("#preview-limit").value || 25);
      state.previewOffset += limit;
      fetchPreviewPage().catch((err) => toast(`翻页失败: ${err.message}`, "error"));
    });

    $("#opt-missing").addEventListener("change", (e) => {
      $("#fill-value-group").style.display = e.target.value === "fill_value" ? "flex" : "none";
    });

    $("#opt-outlier-action").addEventListener("change", (e) => {
      $("#outlier-method-group").style.display = e.target.value === "none" ? "none" : "flex";
    });

    $("#clean-form").addEventListener("submit", runClean);
    $("#groupby-form").addEventListener("submit", runGroupBy);
    $("#timeseries-form").addEventListener("submit", runTimeseries);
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
