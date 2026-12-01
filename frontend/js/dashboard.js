/**
 * AI Solutions Hub - Admin Analytics Dashboard Controller
 * Connects to authenticated /analytics/* endpoints, handles date filtering,
 * Chart.js rendering, loading/empty/error states, and admin key auth.
 */

(function () {
  const SESSION_KEY = 'ash_admin_api_key';

  const state = {
    adminKey: sessionStorage.getItem(SESSION_KEY) || '',
    range: '7d',
    startDate: '',
    endDate: '',
    granularity: 'daily',
    activeWebCall: {
      sdk: null,
      ticketId: null,
      callId: null,
    },
    charts: {
      trends: null,
      typeDist: null,
      priorityDist: null,
      demoRequests: null,
    },
  };

  // DOM References
  const el = {
    sidebar: document.getElementById('admin-sidebar'),
    sidebarBackdrop: document.getElementById('sidebar-backdrop'),
    sidebarClose: document.getElementById('sidebar-close-btn'),
    mobileToggle: document.getElementById('mobile-sidebar-toggle'),
    controls: document.getElementById('dashboard-controls'),
    rangeSelect: document.getElementById('date-range-select'),
    customGroup: document.getElementById('custom-date-group'),
    startDateInput: document.getElementById('custom-start-date'),
    endDateInput: document.getElementById('custom-end-date'),
    applyCustomBtn: document.getElementById('btn-apply-custom'),
    refreshBtn: document.getElementById('btn-refresh-dashboard'),
    logoutBtn: document.getElementById('btn-admin-logout'),
    authGate: document.getElementById('auth-gate-section'),
    authForm: document.getElementById('admin-auth-form'),
    authInput: document.getElementById('admin-key-input'),
    authError: document.getElementById('auth-error-msg'),
    errorState: document.getElementById('dashboard-error-state'),
    errorText: document.getElementById('dashboard-error-text'),
    retryBtn: document.getElementById('btn-retry-load'),
    content: document.getElementById('dashboard-content'),
    emptyBanner: document.getElementById('dashboard-empty-banner'),
  };

  function getApiBase() {
    return (window.CONFIG && typeof CONFIG.getApiBaseUrl === 'function')
      ? CONFIG.getApiBaseUrl()
      : '';
  }

  function buildRangeQuery(extraParams = {}) {
    const params = new URLSearchParams();
    params.set('range', state.range);
    if (state.range === 'custom' && state.startDate && state.endDate) {
      params.set('start_date', state.startDate);
      params.set('end_date', state.endDate);
    }
    Object.entries(extraParams).forEach(([k, v]) => {
      if (v !== undefined && v !== null) params.set(k, v);
    });
    return params.toString();
  }

  async function fetchAnalytics(path, extraParams = {}) {
    const base = getApiBase();
    const qs = buildRangeQuery(extraParams);
    const resp = await fetch(`${base}${path}?${qs}`, {
      method: 'GET',
      headers: {
        'Accept': 'application/json',
        'X-Admin-Key': state.adminKey,
      },
    });

    if (resp.status === 401 || resp.status === 503) {
      let detail = `HTTP ${resp.status}`;
      try {
        const body = await resp.json();
        detail = body.detail || detail;
      } catch {}
      const err = new Error(detail);
      err.status = resp.status;
      throw err;
    }

    if (!resp.ok) {
      let detail = `Request failed (${resp.status})`;
      try {
        const body = await resp.json();
        detail = body.detail || detail;
      } catch {}
      throw new Error(detail);
    }

    return resp.json();
  }

  function showAuthGate(errorMsg = '') {
    el.authGate.style.display = 'block';
    el.content.style.display = 'none';
    el.controls.style.display = 'none';
    el.errorState.style.display = 'none';
    el.logoutBtn.style.display = 'none';
    if (errorMsg) {
      el.authError.textContent = errorMsg;
      el.authError.style.display = 'block';
    } else {
      el.authError.style.display = 'none';
    }
  }

  function showAuthenticatedLayout() {
    el.authGate.style.display = 'none';
    el.controls.style.display = 'flex';
    el.logoutBtn.style.display = 'flex';
  }

  function setKpiLoading() {
    const ids = [
      'kpi-total-inquiries', 'kpi-sales-leads', 'kpi-support-tickets', 'kpi-demo-requests',
      'kpi-conversion-rate', 'kpi-urgent-support', 'kpi-normal-support', 'kpi-open-tickets',
    ];
    ids.forEach(id => {
      const node = document.getElementById(id);
      if (node) {
        node.classList.remove('is-na');
        node.textContent = '...';
      }
    });
  }

  function renderOverview(data) {
    const total = data.total_inquiries;
    const sales = data.sales_leads;
    const support = data.support_tickets;
    const demo = data.demo_requests;
    const conv = data.conversion_rate;
    const prio = data.support_priority;

    // Empty banner
    el.emptyBanner.style.display = total.total_unique === 0 ? 'block' : 'none';

    // 1. Total Inquiries
    document.getElementById('kpi-total-inquiries').textContent = total.total_unique;
    let deltaHtml = '<span class="delta-badge delta-neutral">No prior data</span>';
    if (total.change_pct !== null && total.change_pct !== undefined) {
      const sign = total.change_pct > 0 ? '+' : '';
      const cls = total.change_pct > 0 ? 'delta-up' : (total.change_pct < 0 ? 'delta-down' : 'delta-neutral');
      deltaHtml = `<span class="delta-badge ${cls}">${sign}${total.change_pct}% vs prior</span>`;
    }
    const dupNote = total.duplicates_excluded > 0
      ? `<span>${total.duplicates_excluded} duplicate(s) excluded</span>`
      : '<span>0 duplicates excluded</span>';
    document.getElementById('kpi-total-meta').innerHTML = `${deltaHtml} ${dupNote}`;

    // 2. Sales Leads
    document.getElementById('kpi-sales-leads').textContent = sales.total;
    document.getElementById('kpi-sales-meta').textContent = sales.scoring_available
      ? `Qualified: ${sales.qualified}`
      : 'Lead scoring: Not available';

    // 3. Support Tickets
    document.getElementById('kpi-support-tickets').textContent = support.total;
    document.getElementById('kpi-support-meta').textContent =
      `Open: ${support.open} · Pending: ${support.pending} · Resolved: ${support.resolved}`;

    // 4. Demo Requests
    document.getElementById('kpi-demo-requests').textContent = demo.total;
    const confText = demo.confirmed !== null ? demo.confirmed : 'Not available';
    document.getElementById('kpi-demo-meta').textContent =
      `Pending: ${demo.pending} · Confirmed: ${confText}`;

    // 5. Conversion Rate
    const convEl = document.getElementById('kpi-conversion-rate');
    if (conv.available && conv.rate !== null) {
      convEl.classList.remove('is-na');
      convEl.textContent = `${conv.rate}%`;
      document.getElementById('kpi-conversion-meta').textContent =
        `${conv.converted_leads} / ${conv.eligible_leads} sales leads converted`;
    } else {
      convEl.classList.add('is-na');
      convEl.textContent = 'Not available';
      document.getElementById('kpi-conversion-meta').textContent =
        'Purchase/converted status not tracked';
    }

    // 6. Urgent Support Cases
    document.getElementById('kpi-urgent-support').textContent = prio.urgent_high;
    document.getElementById('kpi-urgent-meta').textContent = prio.critical_available
      ? `Includes ${prio.critical} critical`
      : 'High-priority support tickets';

    // 7. Normal Support Cases
    document.getElementById('kpi-normal-support').textContent = prio.normal;

    // 8. Open Tickets
    document.getElementById('kpi-open-tickets').textContent = support.open;
    document.getElementById('kpi-open-meta').textContent =
      `${support.resolved} resolved in range`;
  }

  function renderTrendsChart(data) {
    const ctx = document.getElementById('trends-chart');
    if (!ctx || typeof Chart === 'undefined') return;
    if (state.charts.trends) state.charts.trends.destroy();

    const labels = data.series.map(s => s.period);
    const salesData = data.series.map(s => s.sales);
    const supportData = data.series.map(s => s.support);

    state.charts.trends = new Chart(ctx, {
      type: 'line',
      data: {
        labels,
        datasets: [
          {
            label: 'Sales Inquiries',
            data: salesData,
            borderColor: '#008dda',
            backgroundColor: 'rgba(0, 141, 218, 0.12)',
            borderWidth: 2.5,
            tension: 0.3,
            fill: true,
          },
          {
            label: 'Support Tickets',
            data: supportData,
            borderColor: '#f59e0b',
            backgroundColor: 'rgba(245, 158, 11, 0.10)',
            borderWidth: 2.5,
            tension: 0.3,
            fill: true,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { position: 'top' },
        },
        scales: {
          y: {
            beginAtZero: true,
            ticks: { precision: 0 },
            grid: { color: '#f1f5f9' },
          },
          x: {
            grid: { display: false },
          },
        },
      },
    });
  }

  function renderDistributionCharts(data) {
    if (typeof Chart === 'undefined') return;

    // Sales vs Support Doughnut
    const typeCtx = document.getElementById('type-dist-chart');
    if (typeCtx) {
      if (state.charts.typeDist) state.charts.typeDist.destroy();
      const t = data.inquiry_type_distribution;
      state.charts.typeDist = new Chart(typeCtx, {
        type: 'doughnut',
        data: {
          labels: ['Sales', 'Support', 'General'],
          datasets: [{
            data: [t.sales, t.support, t.general],
            backgroundColor: ['#008dda', '#f59e0b', '#64748b'],
            borderWidth: 2,
            borderColor: '#ffffff',
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: '62%',
          plugins: { legend: { position: 'bottom' } },
        },
      });
    }

    // Support Priority Doughnut
    const prioCtx = document.getElementById('priority-dist-chart');
    if (prioCtx) {
      if (state.charts.priorityDist) state.charts.priorityDist.destroy();
      const p = data.support_priority_distribution;
      state.charts.priorityDist = new Chart(prioCtx, {
        type: 'doughnut',
        data: {
          labels: ['Urgent / High', 'Normal (Medium)', 'Low'],
          datasets: [{
            data: [p.urgent_high, p.normal_medium, p.low],
            backgroundColor: ['#ef4444', '#0284c7', '#10b981'],
            borderWidth: 2,
            borderColor: '#ffffff',
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: '62%',
          plugins: { legend: { position: 'bottom' } },
        },
      });
    }
  }

  function renderDemoAnalytics(data) {
    const noteEl = document.getElementById('demo-analytics-note');
    if (noteEl && data.note) noteEl.textContent = data.note;

    const ctx = document.getElementById('demo-requests-chart');
    if (ctx && typeof Chart !== 'undefined') {
      if (state.charts.demoRequests) state.charts.demoRequests.destroy();
      state.charts.demoRequests = new Chart(ctx, {
        type: 'bar',
        data: {
          labels: ['Total', 'Pending', 'Confirmed', 'Completed'],
          datasets: [{
            label: 'Demo Requests',
            data: [data.total, data.pending, data.confirmed, data.completed],
            backgroundColor: ['#0b192c', '#f59e0b', '#10b981', '#008dda'],
            borderRadius: 6,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: '#f1f5f9' } },
            x: { grid: { display: false } },
          },
        },
      });
    }

    const tbody = document.getElementById('demo-breakdown-tbody');
    if (tbody) {
      const rows = [
        ['Total Unique Demo Requests', data.total],
        ['Pending Sales Follow-up', data.pending],
        ['Confirmed Calendar Bookings', data.booking_integration_configured ? data.confirmed : 'Not available'],
      ];
      Object.entries(data.by_product || {}).forEach(([prod, count]) => {
        rows.push([`Product: ${prod}`, count]);
      });

      tbody.innerHTML = rows.map(([label, val]) =>
        `<tr><td>${escapeHtml(label)}</td><td>${escapeHtml(String(val))}</td></tr>`
      ).join('');
    }
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function formatPktTime(isoStr) {
    if (!isoStr) return '—';
    try {
      const dt = new Date(isoStr);
      return dt.toLocaleString('en-PK', {
        timeZone: 'Asia/Karachi',
        year: 'numeric',
        month: 'short',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
      }) + ' PKT';
    } catch {
      return isoStr;
    }
  }

  function setAlertCardStatus(ticketId, status, labelText) {
    const pill = document.getElementById(`alert-status-${ticketId}`);
    if (pill) {
      pill.className = `call-status-pill ${status}`;
      pill.textContent = labelText || status.charAt(0).toUpperCase() + status.slice(1);
    }
    const listenBtn = document.getElementById(`btn-listen-${ticketId}`);
    const endBtn = document.getElementById(`btn-end-${ticketId}`);
    const isActive = status === 'connecting' || status === 'connected';
    if (listenBtn) listenBtn.disabled = isActive;
    if (endBtn) endBtn.style.display = isActive ? 'inline-flex' : 'none';
  }

  async function syncCallStatus(ticketId, status, callId = null, errorMessage = null) {
    try {
      const base = getApiBase();
      await fetch(`${base}/analytics/urgent-alerts/${ticketId}/status`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Admin-Key': state.adminKey,
        },
        body: JSON.stringify({
          status,
          retell_call_id: callId,
          error_message: errorMessage,
        }),
      });
    } catch (e) {
      console.warn('Could not sync call status:', e);
    }
  }

  function showAlertError(ticketId, msg) {
    const errBanner = document.getElementById('urgent-alerts-error');
    if (errBanner) {
      errBanner.textContent = msg;
      errBanner.style.display = 'block';
    }
    const fb = document.getElementById(`alert-fallback-${ticketId}`);
    if (fb) fb.style.display = 'block';
  }

  async function startRetellWebCall(ticketId) {
    const errBanner = document.getElementById('urgent-alerts-error');
    if (errBanner) errBanner.style.display = 'none';

    if (state.activeWebCall.sdk && state.activeWebCall.ticketId !== null) {
      showAlertError(ticketId, `A Web Call is already active for Ticket #${state.activeWebCall.ticketId}. End it first.`);
      return;
    }

    setAlertCardStatus(ticketId, 'connecting', 'Connecting...');

    try {
      // 1. Request microphone permission only after admin clicks Listen
      if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        stream.getTracks().forEach(t => t.stop());
      }

      // 2. Create authenticated Web Call session on backend
      const base = getApiBase();
      const resp = await fetch(`${base}/analytics/urgent-alerts/${ticketId}/web-call`, {
        method: 'POST',
        headers: {
          'Accept': 'application/json',
          'X-Admin-Key': state.adminKey,
        },
      });

      const body = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(body.detail || `Failed to create Web Call session (HTTP ${resp.status})`);
      }

      // 3. Load official Retell Web SDK dynamically
      const { RetellWebClient } = await import('https://cdn.jsdelivr.net/npm/retell-client-js-sdk/+esm');
      const sdk = new RetellWebClient();

      state.activeWebCall = { sdk, ticketId, callId: body.call_id };

      if (typeof sdk.on === 'function') {
        sdk.on('call_started', () => {
          setAlertCardStatus(ticketId, 'connected', 'Connected');
          syncCallStatus(ticketId, 'connected', body.call_id);
        });
        sdk.on('call_ended', () => {
          setAlertCardStatus(ticketId, 'ended', 'Ended');
          syncCallStatus(ticketId, 'ended', body.call_id);
          state.activeWebCall = { sdk: null, ticketId: null, callId: null };
        });
        sdk.on('error', (sdkErr) => {
          const msg = (sdkErr && sdkErr.message) ? sdkErr.message : 'Retell Web SDK audio error';
          setAlertCardStatus(ticketId, 'failed', 'Failed');
          showAlertError(ticketId, `Web Call error: ${msg}. Alert details are shown below.`);
          syncCallStatus(ticketId, 'failed', body.call_id, msg);
          state.activeWebCall = { sdk: null, ticketId: null, callId: null };
        });
      }

      await sdk.startCall({ accessToken: body.access_token });
      setAlertCardStatus(ticketId, 'connected', 'Connected');
    } catch (err) {
      console.error('Retell Web Call failed:', err);
      setAlertCardStatus(ticketId, 'failed', 'Failed');
      showAlertError(ticketId, `${err.message}. You can read the alert briefing directly below.`);
      syncCallStatus(ticketId, 'failed', null, err.message);
      state.activeWebCall = { sdk: null, ticketId: null, callId: null };
    }
  }

  function stopRetellWebCall(ticketId) {
    if (state.activeWebCall.sdk && typeof state.activeWebCall.sdk.stopCall === 'function') {
      try {
        state.activeWebCall.sdk.stopCall();
      } catch (e) {
        console.warn('stopCall error:', e);
      }
    }
    setAlertCardStatus(ticketId, 'ended', 'Ended');
    syncCallStatus(ticketId, 'ended', state.activeWebCall.callId);
    state.activeWebCall = { sdk: null, ticketId: null, callId: null };
  }

  function renderUrgentAlerts(data) {
    const listEl = document.getElementById('urgent-alerts-list');
    const badgeEl = document.getElementById('urgent-alerts-count-badge');
    const errBanner = document.getElementById('urgent-alerts-error');
    if (errBanner) errBanner.style.display = 'none';

    const alerts = (data && data.alerts) ? data.alerts : [];
    if (badgeEl) {
      badgeEl.textContent = `${alerts.length} Alert${alerts.length === 1 ? '' : 's'}`;
      badgeEl.className = alerts.length > 0 ? 'badge badge-danger' : 'badge badge-neutral';
    }

    if (!listEl) return;
    if (alerts.length === 0) {
      listEl.innerHTML =
        '<div style="text-align:center; padding:1.5rem; color:var(--color-text-muted); font-size:0.9rem;">No HIGH or CRITICAL support alerts in this date range.</div>';
      return;
    }

    listEl.innerHTML = alerts.map(alert => {
      const prioClass = alert.priority === 'CRITICAL' ? 'critical' : 'high';
      const statusNorm = (alert.call_status || 'pending').toLowerCase();
      const statusLabel = statusNorm.charAt(0).toUpperCase() + statusNorm.slice(1);
      return `
        <div class="urgent-alert-card" data-ticket-id="${escapeHtml(alert.ticket_id)}">
          <div class="urgent-alert-top">
            <div class="urgent-alert-badges">
              <span class="priority-pill ${prioClass}">${escapeHtml(alert.priority)}</span>
              <span style="font-family:var(--font-mono); font-size:0.82rem; font-weight:700; color:var(--color-primary);">Ticket #${escapeHtml(alert.ticket_id)}</span>
              <span id="alert-status-${escapeHtml(alert.ticket_id)}" class="call-status-pill ${escapeHtml(statusNorm)}">${escapeHtml(statusLabel)}</span>
            </div>
            <span style="font-size:0.8rem; color:var(--color-text-light);">${escapeHtml(formatPktTime(alert.created_at))}</span>
          </div>
          <div class="urgent-alert-meta">
            <span><strong>Customer:</strong> ${escapeHtml(alert.customer_name)}</span>
            <span><strong>Email:</strong> ${escapeHtml(alert.customer_email)}</span>
            <span><strong>Product:</strong> ${escapeHtml(alert.product)}</span>
          </div>
          <div class="urgent-alert-summary">Summary: ${escapeHtml(alert.issue_summary)}</div>
          <div class="urgent-alert-message">${escapeHtml(alert.message)}</div>
          <div class="urgent-alert-actions">
            <button type="button" class="btn btn-primary btn-sm btn-listen-alert" id="btn-listen-${escapeHtml(alert.ticket_id)}" data-ticket-id="${escapeHtml(alert.ticket_id)}">
              LISTEN TO AI ALERT
            </button>
            <button type="button" class="btn btn-secondary btn-sm btn-end-alert" id="btn-end-${escapeHtml(alert.ticket_id)}" data-ticket-id="${escapeHtml(alert.ticket_id)}" style="display:none; border-color:#ef4444; color:#b91c1c;">
              End Call
            </button>
            <button type="button" class="btn btn-secondary btn-sm btn-toggle-fallback" data-ticket-id="${escapeHtml(alert.ticket_id)}">
              Read Briefing
            </button>
          </div>
          <div id="alert-fallback-${escapeHtml(alert.ticket_id)}" class="alert-fallback-box" style="display:none;">
            <strong>AI Briefing Text:</strong> ${escapeHtml(alert.fallback_text)}
          </div>
        </div>
      `;
    }).join('');

    listEl.querySelectorAll('.btn-listen-alert').forEach(btn => {
      btn.addEventListener('click', () => startRetellWebCall(Number(btn.dataset.ticketId)));
    });
    listEl.querySelectorAll('.btn-end-alert').forEach(btn => {
      btn.addEventListener('click', () => stopRetellWebCall(Number(btn.dataset.ticketId)));
    });
    listEl.querySelectorAll('.btn-toggle-fallback').forEach(btn => {
      btn.addEventListener('click', () => {
        const box = document.getElementById(`alert-fallback-${btn.dataset.ticketId}`);
        if (box) box.style.display = box.style.display === 'none' ? 'block' : 'none';
      });
    });
  }

  async function loadDashboard() {
    if (!state.adminKey) {
      showAuthGate();
      return;
    }

    showAuthenticatedLayout();
    el.errorState.style.display = 'none';
    el.content.style.display = 'block';
    setKpiLoading();

    try {
      const [overview, trends, distribution, demos, urgentAlerts] = await Promise.all([
        fetchAnalytics('/analytics/overview'),
        fetchAnalytics('/analytics/trends', { granularity: state.granularity }),
        fetchAnalytics('/analytics/distribution'),
        fetchAnalytics('/analytics/demo-requests'),
        fetchAnalytics('/analytics/urgent-alerts'),
      ]);

      renderOverview(overview);
      renderTrendsChart(trends);
      renderDistributionCharts(distribution);
      renderDemoAnalytics(demos);
      renderUrgentAlerts(urgentAlerts);
    } catch (err) {
      console.error('Dashboard load error:', err);
      if (err.status === 401) {
        sessionStorage.removeItem(SESSION_KEY);
        state.adminKey = '';
        showAuthGate('Invalid admin API key. Please check ADMIN_API_KEY and try again.');
        return;
      }
      if (err.status === 503 && String(err.message).includes('ADMIN_API_KEY')) {
        showAuthGate(err.message);
        return;
      }
      el.content.style.display = 'none';
      el.errorText.textContent = err.message;
      el.errorState.style.display = 'block';
    }
  }

  // Event Listeners
  document.addEventListener('DOMContentLoaded', () => {
    // Auth form submit
    if (el.authForm) {
      el.authForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const key = el.authInput.value.trim();
        if (!key) return;
        state.adminKey = key;
        sessionStorage.setItem(SESSION_KEY, key);
        el.authInput.value = '';
        loadDashboard();
      });
    }

    // Logout / lock
    if (el.logoutBtn) {
      el.logoutBtn.addEventListener('click', () => {
        sessionStorage.removeItem(SESSION_KEY);
        state.adminKey = '';
        showAuthGate();
      });
    }

    // Date range preset change
    if (el.rangeSelect) {
      el.rangeSelect.addEventListener('change', () => {
        state.range = el.rangeSelect.value;
        if (state.range === 'custom') {
          el.customGroup.classList.add('visible');
        } else {
          el.customGroup.classList.remove('visible');
          loadDashboard();
        }
      });
    }

    // Custom date apply
    if (el.applyCustomBtn) {
      el.applyCustomBtn.addEventListener('click', () => {
        const s = el.startDateInput.value;
        const e = el.endDateInput.value;
        if (!s || !e) {
          alert('Please select both a start date and an end date.');
          return;
        }
        state.startDate = s;
        state.endDate = e;
        loadDashboard();
      });
    }

    // Refresh & retry
    if (el.refreshBtn) el.refreshBtn.addEventListener('click', loadDashboard);
    if (el.retryBtn) el.retryBtn.addEventListener('click', loadDashboard);

    // Trend granularity tabs
    document.querySelectorAll('.granularity-tab').forEach(btn => {
      btn.addEventListener('click', async () => {
        document.querySelectorAll('.granularity-tab').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.granularity = btn.dataset.granularity;
        try {
          const trends = await fetchAnalytics('/analytics/trends', { granularity: state.granularity });
          renderTrendsChart(trends);
        } catch (err) {
          console.error('Trends update error:', err);
        }
      });
    });

    function closeSidebar() {
      if (el.sidebar) el.sidebar.classList.remove('open');
      if (el.sidebarBackdrop) el.sidebarBackdrop.classList.remove('visible');
    }

    function openSidebar() {
      if (el.sidebar) el.sidebar.classList.add('open');
      if (el.sidebarBackdrop) el.sidebarBackdrop.classList.add('visible');
    }

    // Sidebar section links & mobile drawer
    document.querySelectorAll('.sidebar-link[data-target]').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.sidebar-link[data-target]').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const target = document.getElementById(btn.dataset.target);
        if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        closeSidebar();
      });
    });

    if (el.mobileToggle && el.sidebar) {
      el.mobileToggle.addEventListener('click', () => {
        if (el.sidebar.classList.contains('open')) {
          closeSidebar();
        } else {
          openSidebar();
        }
      });
    }

    if (el.sidebarClose) {
      el.sidebarClose.addEventListener('click', closeSidebar);
    }

    if (el.sidebarBackdrop) {
      el.sidebarBackdrop.addEventListener('click', closeSidebar);
    }

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeSidebar();
    });

    // Initial load
    loadDashboard();
  });
})();
