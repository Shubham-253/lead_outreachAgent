/* ─────────────────────────────────────────────────────────
   AI Sales Agent Dashboard — JavaScript
   Connects to FastAPI backend at http://localhost:8000
───────────────────────────────────────────────────────── */

const API = 'http://localhost:8000/api';

// ── State ────────────────────────────────────────────────────────────────
let allLeads = [];
let currentPage = 'dashboard';

// ── Navigation ───────────────────────────────────────────────────────────
function navigate(page) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  document.getElementById('page-' + page)?.classList.add('active');
  document.querySelector(`[data-page="${page}"]`)?.classList.add('active');
  currentPage = page;

  const titles = {
    dashboard: ['Dashboard', 'Overview of your AI sales pipeline'],
    leads: ['Leads', 'All companies in your pipeline'],
    pipeline: ['Pipeline', 'Kanban view of your sales stages'],
    agents: ['Run Agents', 'Trigger AI agents manually'],
  };
  const [title, sub] = titles[page] || ['', ''];
  document.getElementById('page-title').textContent = title;
  document.getElementById('page-sub').textContent = sub;

  if (page === 'leads') loadLeads();
  if (page === 'pipeline') loadKanban();
}

// ── Data fetching ─────────────────────────────────────────────────────────
async function apiFetch(path, opts = {}) {
  try {
    const res = await fetch(API + path, {
      headers: { 'Content-Type': 'application/json' },
      ...opts,
    });
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
    return await res.json();
  } catch (err) {
    console.error('API error:', path, err);
    return null;
  }
}

// ── Dashboard init ────────────────────────────────────────────────────────
async function loadDashboard() {
  const [stats, leads] = await Promise.all([
    apiFetch('/stats'),
    apiFetch('/leads?limit=10&min_score=1'),
  ]);

  if (!stats) { showApiError(); return; }

  // Company name
  const health = await apiFetch('/health');
  if (health) document.getElementById('company-name').textContent = health.company;

  // KPIs
  document.getElementById('kpi-total-val').textContent = stats.total.toLocaleString();
  document.getElementById('kpi-sent-val').textContent = stats.emails_sent.toLocaleString();
  document.getElementById('kpi-reply-val').textContent = stats.reply_rate + '%';
  document.getElementById('kpi-meetings-val').textContent = stats.meetings_booked.toLocaleString();
  document.getElementById('kpi-score-val').textContent = stats.avg_fit_score.toFixed(0);

  // Funnel
  renderFunnel(stats.by_status);

  // Industries
  renderIndustries(stats.top_industries);

  // Top leads table
  if (leads) renderLeadsTable(leads, 'top-leads-table', true);
}

// ── Pipeline Funnel ────────────────────────────────────────────────────────
const FUNNEL_STAGES = [
  { key: 'new', label: 'New', color: '#4b5563' },
  { key: 'enriched', label: 'Enriched', color: '#3b82f6' },
  { key: 'scored', label: 'Scored', color: '#f97316' },
  { key: 'email_drafted', label: 'Drafted', color: '#a855f7' },
  { key: 'email_sent', label: 'Sent', color: '#6c63ff' },
  { key: 'followed_up', label: 'Followed Up', color: '#f59e0b' },
  { key: 'replied', label: 'Replied', color: '#22c55e' },
  { key: 'meeting_booked', label: 'Meeting 📅', color: '#10b981' },
];

function renderFunnel(byStatus) {
  const total = Object.values(byStatus).reduce((a, b) => a + b, 0);
  const container = document.getElementById('funnel-container');
  if (!total) { container.innerHTML = '<p style="color:var(--text-muted);text-align:center;padding:2rem;">No leads yet</p>'; return; }

  container.innerHTML = FUNNEL_STAGES.map(stage => {
    const count = byStatus[stage.key] || 0;
    const pct = Math.max((count / total) * 100, count > 0 ? 4 : 0);
    return `
      <div class="funnel-step">
        <div class="funnel-label">${stage.label}</div>
        <div class="funnel-bar-wrap">
          <div class="funnel-bar" style="width:${pct}%;background:${stage.color};">
            ${count > 0 ? `<span class="funnel-count">${count}</span>` : ''}
          </div>
        </div>
      </div>`;
  }).join('');
}

function renderIndustries(industries) {
  const container = document.getElementById('industry-bars');
  if (!industries?.length) { container.innerHTML = '<p style="color:var(--text-muted)">No data</p>'; return; }
  const max = industries[0].count;
  container.innerHTML = industries.map(ind => `
    <div class="industry-row">
      <div class="industry-meta">
        <span class="industry-name">${ind.industry}</span>
        <span class="industry-count">${ind.count}</span>
      </div>
      <div class="industry-bar-wrap">
        <div class="industry-bar" style="width:${(ind.count/max)*100}%"></div>
      </div>
    </div>`).join('');
}

// ── Leads table ────────────────────────────────────────────────────────────
function renderLeadsTable(leads, containerId, compact = false) {
  const container = document.getElementById(containerId);
  if (!leads.length) {
    container.innerHTML = '<p style="color:var(--text-muted);padding:1.5rem;text-align:center;">No leads found</p>';
    return;
  }

  const cols = compact
    ? ['Company', 'Industry', 'Score', 'Priority', 'Status', '']
    : ['Company', 'Industry', 'Region', 'Contact', 'Score', 'Priority', 'Status', ''];

  container.innerHTML = `
    <table>
      <thead><tr>${cols.map(c => `<th>${c}</th>`).join('')}</tr></thead>
      <tbody>
        ${leads.map(lead => `
          <tr onclick="openLead(${lead.id})">
            <td>${lead.company_name}</td>
            <td>${lead.industry || '—'}</td>
            ${!compact ? `<td>${lead.region || '—'}</td>` : ''}
            ${!compact ? `<td>${lead.primary_contact_name || '—'}</td>` : ''}
            <td>${scoreBadge(lead.fit_score)}</td>
            <td>${priorityBadge(lead.priority)}</td>
            <td>${statusPill(lead.status)}</td>
            <td onclick="event.stopPropagation()">
              ${(lead.primary_contact_linkedin || lead.linkedin_url) ? `
                <a href="${lead.primary_contact_linkedin || lead.linkedin_url}" target="_blank" class="li-table-btn" title="Open LinkedIn profile">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><path d="M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433a2.062 2.062 0 0 1-2.063-2.065 2.064 2.064 0 1 1 2.063 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z"/></svg>
                </a>` : ''}
            </td>
          </tr>`).join('')}
      </tbody>
    </table>`;
}

function scoreBadge(score) {
  if (!score) return '<span style="color:var(--text-muted)">—</span>';
  const cls = score >= 70 ? 'score-high' : score >= 40 ? 'score-mid' : 'score-low';
  return `<span class="score-badge ${cls}">${Math.round(score)}</span>`;
}

function priorityBadge(p) {
  if (!p) return '—';
  const cls = p === 'high' ? 'priority-high' : p === 'medium' ? 'priority-medium' : 'priority-low';
  const icon = p === 'high' ? '🔥' : p === 'medium' ? '⚡' : '•';
  return `<span class="priority-badge ${cls}">${icon} ${p}</span>`;
}

function statusPill(status) {
  if (!status) return '';
  const label = status.replace(/_/g, ' ');
  return `<span class="status-pill pill-${status}">${label}</span>`;
}

// ── Leads page ────────────────────────────────────────────────────────────
async function loadLeads() {
  document.getElementById('leads-table').innerHTML = '<div class="loading-spinner" style="padding:2rem;"></div>';
  const status = document.getElementById('filter-status').value;
  const priority = document.getElementById('filter-priority').value;
  const search = document.getElementById('lead-search').value;

  let url = '/leads?limit=100';
  if (status) url += `&status=${status}`;
  if (priority) url += `&priority=${priority}`;
  if (search) url += `&search=${encodeURIComponent(search)}`;

  const leads = await apiFetch(url);
  allLeads = leads || [];
  renderLeadsTable(allLeads, 'leads-table', false);
}

function searchLeads() { debounce(loadLeads, 300)(); }
function filterLeads() { loadLeads(); }

// ── Kanban ────────────────────────────────────────────────────────────────
const KANBAN_STAGES = [
  { key: 'new', label: '⬜ New' },
  { key: 'enriched', label: '🔵 Enriched' },
  { key: 'scored', label: '🟡 Scored' },
  { key: 'email_drafted', label: '✏️ Drafted' },
  { key: 'email_sent', label: '📤 Sent' },
  { key: 'followed_up', label: '🔄 Followed Up' },
  { key: 'replied', label: '💬 Replied' },
  { key: 'meeting_booked', label: '📅 Meeting' },
];

async function loadKanban() {
  document.getElementById('kanban-board').innerHTML = '<div class="loading-spinner"></div>';
  const leads = await apiFetch('/leads?limit=200');
  if (!leads) return;

  // Group by status
  const grouped = {};
  KANBAN_STAGES.forEach(s => grouped[s.key] = []);
  leads.forEach(l => {
    if (grouped[l.status] !== undefined) grouped[l.status].push(l);
    else grouped['new']?.push(l);
  });

  document.getElementById('kanban-board').innerHTML = KANBAN_STAGES.map(stage => `
    <div class="kanban-col">
      <div class="kanban-col-header">
        <span class="kanban-col-title">${stage.label}</span>
        <span class="kanban-col-count">${grouped[stage.key].length}</span>
      </div>
      ${grouped[stage.key].map(lead => `
        <div class="kanban-card" onclick="openLead(${lead.id})">
          <div class="kanban-company">${lead.company_name}</div>
          <div class="kanban-industry">${lead.industry || '—'}</div>
          ${lead.fit_score ? `<div class="kanban-score">⚡ Score: ${Math.round(lead.fit_score)}</div>` : ''}
        </div>`).join('')}
    </div>`).join('');
}

// ── Lead modal ────────────────────────────────────────────────────────────
async function openLead(id) {
  document.getElementById('modal-overlay').classList.add('open');
  document.getElementById('modal-body').innerHTML = '<div class="loading-spinner"></div>';

  const [lead, emails, events] = await Promise.all([
    apiFetch(`/leads/${id}`),
    apiFetch(`/leads/${id}/emails`),
    apiFetch(`/leads/${id}/events`),
  ]);

  if (!lead) { document.getElementById('modal-body').innerHTML = '<p>Error loading lead</p>'; return; }

  document.getElementById('modal-title').textContent = lead.company_name;

  const liBtn = document.getElementById('modal-linkedin-btn');
  const liUrl = lead.primary_contact_linkedin || lead.linkedin_url;
  if (liUrl) {
    liBtn.href = liUrl;
    liBtn.style.display = 'inline-flex';
  } else {
    liBtn.style.display = 'none';
  }

  let scoreData = {};
  try { if (lead.fit_score_reason) scoreData = JSON.parse(lead.fit_score_reason || '{}'); } catch {}

  const newsItems = (() => { try { return JSON.parse(lead.recent_news || '[]'); } catch { return []; } })();

  document.getElementById('modal-body').innerHTML = `
    <div class="detail-grid">
      <div class="detail-field"><label>Industry</label><span>${lead.industry || '—'}</span></div>
      <div class="detail-field"><label>Region</label><span>${lead.region || '—'}</span></div>
      <div class="detail-field"><label>Size</label><span>${lead.company_size || '—'}</span></div>
      <div class="detail-field"><label>Status</label><span>${statusPill(lead.status)}</span></div>
      <div class="detail-field"><label>Fit Score</label><span>${scoreBadge(lead.fit_score)} ${lead.priority ? priorityBadge(lead.priority) : ''}</span></div>
      <div class="detail-field"><label>Website</label><span>${lead.website ? `<a href="${lead.website}" target="_blank" style="color:var(--accent)">${lead.website}</a>` : '—'}</span></div>
      <div class="detail-field"><label>Contact</label><span>${lead.primary_contact_name || '—'} ${lead.primary_contact_title ? `<em style="color:var(--text-muted)">(${lead.primary_contact_title})</em>` : ''}</span></div>
      <div class="detail-field">
        <label>Email</label>
        <div style="display:flex;align-items:center;gap:6px">
          <input type="text" id="edit-email-${lead.id}" class="edit-input" style="flex:1;font-size:0.82rem" value="${lead.primary_contact_email || ''}" placeholder="email@company.com" />
          <button class="btn btn-sm btn-ghost" onclick="saveContactField(${lead.id},'primary_contact_email','edit-email-${lead.id}')" style="white-space:nowrap;padding:4px 8px">Save</button>
        </div>
      </div>
      <div class="detail-field">
        <label>LinkedIn URL</label>
        <div style="display:flex;align-items:center;gap:6px">
          <input type="text" id="edit-li-${lead.id}" class="edit-input" style="flex:1;font-size:0.82rem" value="${lead.primary_contact_linkedin || ''}" placeholder="https://linkedin.com/in/..." />
          <button class="btn btn-sm btn-ghost" onclick="saveContactField(${lead.id},'primary_contact_linkedin','edit-li-${lead.id}')" style="white-space:nowrap;padding:4px 8px">Save</button>
        </div>
        ${lead.primary_contact_linkedin ? `<a href="${lead.primary_contact_linkedin}" target="_blank" style="font-size:0.75rem;color:var(--accent-blue);margin-top:2px;display:inline-block">Open profile →</a>` : ''}
      </div>
    </div>

    ${lead.enriched_pain_point ? `
    <div class="detail-section">
      <h4>🎯 Live Pain Point (Enriched)</h4>
      <p style="font-size:0.88rem;color:var(--text-secondary);line-height:1.6">${lead.enriched_pain_point}</p>
    </div>` : (lead.pain_point ? `
    <div class="detail-section">
      <h4>🎯 Pain Point (List)</h4>
      <p style="font-size:0.88rem;color:var(--text-secondary);line-height:1.6">${lead.pain_point}</p>
    </div>` : '')}

    ${lead.ai_solution ? `
    <div class="detail-section">
      <h4>🤖 AI Opportunity</h4>
      <p style="font-size:0.88rem;color:var(--text-secondary);line-height:1.6">${lead.ai_solution}</p>
    </div>` : ''}

    ${scoreData.key_talking_point ? `
    <div class="detail-section">
      <h4>💡 Key Talking Point</h4>
      <p style="font-size:0.88rem;color:var(--accent-orange);line-height:1.6">${scoreData.key_talking_point}</p>
    </div>` : ''}

    ${(() => {
      let signals = [];
      try { signals = JSON.parse(lead.buying_signals || '[]'); } catch(e) {}
      if (!signals.length) return '';
      const weightColor = w => w === 'high' ? 'var(--accent-green)' : w === 'medium' ? 'var(--accent-orange)' : 'var(--text-muted)';
      return '<div class="detail-section"><h4>📈 Buying Signals</h4><div style="display:flex;flex-direction:column;gap:6px;margin-top:6px">' +
        signals.map(s =>
          '<div style="display:flex;align-items:flex-start;gap:8px;font-size:0.82rem;">' +
          '<span style="color:' + weightColor(s.weight) + ';font-weight:700;white-space:nowrap;min-width:52px;text-transform:uppercase">' + (s.weight||'') + '</span>' +
          '<span style="color:var(--text-secondary);flex:1">' + s.signal + '</span>' +
          (s.source ? '<a href="' + s.source + '" target="_blank" style="color:var(--text-muted);font-size:0.72rem;white-space:nowrap">↗</a>' : '') +
          '</div>'
        ).join('') +
        '</div></div>';
    })()}

    ${newsItems.length ? `
    <div class="detail-section">
      <h4>📰 Recent News</h4>
      ${newsItems.map(n => `<p style="font-size:0.82rem;color:var(--text-muted);margin-bottom:4px">• <a href="${n.url}" target="_blank" style="color:var(--accent-blue)">${n.title}</a></p>`).join('')}
    </div>` : ''}

    ${emails?.length ? `
    <div class="detail-section">
      <h4>📧 Email Drafts</h4>
      ${emails.map(e => `
        <div class="email-draft-card">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <div class="email-draft-type">
              ${e.email_type.replace(/_/g, ' ')} 
              ${e.is_sent ? '<span class="sent-badge">✓ Sent</span>' : ''}
            </div>
            ${!e.is_sent && e.email_type === 'initial' ? `
              <button class="btn btn-sm btn-primary" onclick="sendSpecificEmail(${lead.id})" id="btn-send-${lead.id}">🚀 Send Draft</button>
            ` : ''}
          </div>
          ${!e.is_sent ? `
            <input type="text" id="draft-subject-${lead.id}" class="email-draft-subject edit-input" value="${e.subject.replace(/"/g, '&quot;')}" />
            <textarea id="draft-body-${lead.id}" class="email-draft-body edit-area">${e.body || ''}</textarea>
          ` : `
            <div class="email-draft-subject">${e.subject}</div>
            <div class="email-draft-body">${e.body || ''}</div>
          `}
        </div>`).join('')}
    </div>` : ''}

    ${events?.length ? `
    <div class="detail-section">
      <h4>📋 Activity Log</h4>
      ${events.map(ev => `
        <div style="display:flex;gap:12px;padding:8px 0;border-bottom:1px solid var(--border);font-size:0.82rem;">
          <span style="color:var(--text-muted);white-space:nowrap">${new Date(ev.occurred_at).toLocaleDateString()}</span>
          <span style="color:var(--text-secondary)">${ev.event_type} ${ev.reply_classification ? `→ <span style="color:var(--accent-green)">${ev.reply_classification}</span>` : ''}</span>
        </div>`).join('')}
    </div>` : ''}
  `;
}

function closeModal() {
  document.getElementById('modal-overlay').classList.remove('open');
}

// ── Contact field manual edit ─────────────────────────────────────────────
async function saveContactField(leadId, field, inputId) {
  const input = document.getElementById(inputId);
  if (!input) return;
  const value = input.value.trim();
  const res = await apiFetch(`/leads/${leadId}/contact`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ [field]: value }),
  });
  if (res) {
    input.style.borderColor = 'var(--accent-green)';
    setTimeout(() => { input.style.borderColor = ''; }, 1500);
    // Update the LinkedIn header button if that field was saved
    if (field === 'primary_contact_linkedin') {
      const liBtn = document.getElementById('modal-linkedin-btn');
      if (liBtn && value) { liBtn.href = value; liBtn.style.display = 'inline-flex'; }
    }
  }
}

// ── Selective Send ────────────────────────────────────────────────────────
async function sendSpecificEmail(leadId) {
  const btn = document.getElementById(`btn-send-${leadId}`);
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Sending...';
  }

  const subjectInput = document.getElementById(`draft-subject-${leadId}`);
  const bodyInput = document.getElementById(`draft-body-${leadId}`);

  const payload = {
    lead_ids: [leadId], 
    dry_run: false
  };

  if (subjectInput && bodyInput) {
    payload.subject_override = subjectInput.value;
    payload.body_override = bodyInput.value;
  }

  const result = await apiFetch('/agents/send_selected', {
    method: 'POST',
    body: JSON.stringify(payload),
  });

  if (result && result.sent > 0) {
    if (btn) {
      btn.textContent = '✓ Sent';
      btn.classList.remove('btn-primary');
      btn.style.backgroundColor = 'var(--accent-green)';
    }
    // Refresh modal
    setTimeout(() => openLead(leadId), 1000);
  } else {
    if (btn) {
      btn.textContent = '✗ Failed';
      btn.style.backgroundColor = '#ef4444';
      setTimeout(() => { btn.disabled = false; btn.textContent = '🚀 Send Draft'; }, 2000);
    }
    alert('Failed to send email. Check API logs (and verify SMTP credentials in .env).');
  }
}

// ── Agent runner ──────────────────────────────────────────────────────────
async function runAgent(agentName) {
  const resultEl = document.getElementById(`result-${agentName}`);
  resultEl.textContent = '⏳ Running...';
  resultEl.style.color = 'var(--accent-orange)';

  let body = {};
  if (agentName === 'ingest') {
    body.filepath = document.getElementById('ingest-filepath')?.value || '';
  } else if (agentName === 'enrich') {
    body.limit = parseInt(document.getElementById('enrich-limit')?.value || '20');
  } else if (agentName === 'score') {
    body.limit = parseInt(document.getElementById('score-limit')?.value || '50');
  } else if (agentName === 'draft') {
    body.limit = parseInt(document.getElementById('draft-limit')?.value || '20');
  } else if (agentName === 'send') {
    body.limit = parseInt(document.getElementById('send-limit')?.value || '10');
    body.dry_run = document.getElementById('send-dryrun')?.checked ?? true;
  } else if (agentName === 'followup') {
    body.dry_run = document.getElementById('followup-dryrun')?.checked ?? true;
  }

  const result = await apiFetch(`/agents/${agentName}`, {
    method: 'POST',
    body: JSON.stringify(body),
  });

  if (result) {
    const summary = Object.entries(result)
      .map(([k, v]) => `${k}: ${v}`)
      .join(' | ');
    resultEl.textContent = '✓ ' + summary;
    resultEl.style.color = 'var(--accent-green)';
    if (currentPage === 'dashboard') loadDashboard();
    if (currentPage === 'leads') loadLeads();
  } else {
    resultEl.textContent = '✗ Failed — check API server is running';
    resultEl.style.color = '#ef4444';
  }
}

// ── Refresh ───────────────────────────────────────────────────────────────
function refreshData() {
  if (currentPage === 'dashboard') loadDashboard();
  if (currentPage === 'leads') loadLeads();
  if (currentPage === 'pipeline') loadKanban();
}

// ── Helpers ───────────────────────────────────────────────────────────────
function showApiError() {
  document.querySelectorAll('.kpi-value').forEach(el => el.textContent = '—');
  document.getElementById('funnel-container').innerHTML =
    '<p style="color:#ef4444;text-align:center;padding:1rem">⚠️ API not reachable — start the server with: uvicorn api:app --reload</p>';
}

function debounce(fn, delay) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), delay); };
}

// ── Init ──────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  loadDashboard();
});
