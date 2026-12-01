/**
 * AI Solutions Hub - Live Demo Controller
 * Manages the interactive submission form, prompt templates, loading states,
 * and renders verified real backend responses.
 */

// ------------------------------------------------------------------
// Email validation helpers (mirrors backend logic, no dependencies)
// ------------------------------------------------------------------
const EMAIL_KNOWN_PROVIDERS = [
  'gmail.com', 'outlook.com', 'hotmail.com', 'yahoo.com', 'icloud.com',
  'live.com', 'msn.com', 'protonmail.com', 'zoho.com', 'yandex.com',
];

const EMAIL_RE = /^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$/;

/**
 * Simple Jaro-Winkler–inspired similarity for domain typo detection.
 * Returns similarity score 0–1 between two strings.
 */
function _stringSimilarity(a, b) {
  if (a === b) return 1;
  const longer = a.length > b.length ? a : b;
  const shorter = a.length > b.length ? b : a;
  if (longer.length === 0) return 1;
  const matchDistance = Math.floor(longer.length / 2) - 1;
  const longerMatches = new Array(longer.length).fill(false);
  const shorterMatches = new Array(shorter.length).fill(false);
  let matches = 0;
  let transpositions = 0;
  for (let i = 0; i < longer.length; i++) {
    const start = Math.max(0, i - matchDistance);
    const end = Math.min(i + matchDistance + 1, shorter.length);
    for (let j = start; j < end; j++) {
      if (shorterMatches[j] || longer[i] !== shorter[j]) continue;
      longerMatches[i] = true;
      shorterMatches[j] = true;
      matches++;
      break;
    }
  }
  if (matches === 0) return 0;
  const matchedLonger = longer.split('').filter((_, i) => longerMatches[i]);
  const matchedShorter = shorter.split('').filter((_, i) => shorterMatches[i]);
  for (let i = 0; i < matchedLonger.length; i++) {
    if (matchedLonger[i] !== matchedShorter[i]) transpositions++;
  }
  return (matches / longer.length + matches / shorter.length +
    (matches - transpositions / 2) / matches) / 3;
}

/**
 * Validate an email address on the frontend.
 * Returns { valid: bool, suggestion: string|null, hint: string }
 */
function validateEmailFrontend(email) {
  email = (email || '').trim();
  if (!email) return { valid: true, suggestion: null, hint: '' }; // optional field

  if (email.includes(' '))
    return { valid: false, suggestion: null, hint: 'Email address must not contain spaces.' };

  const atCount = (email.match(/@/g) || []).length;
  if (atCount !== 1)
    return { valid: false, suggestion: null, hint: 'Email address must contain exactly one @ symbol.' };

  const [local, domain] = email.split('@');
  if (!local)
    return { valid: false, suggestion: null, hint: 'Email address is missing the username before @.' };
  if (!domain)
    return { valid: false, suggestion: null, hint: 'Email address is missing the domain after @.' };

  if (!EMAIL_RE.test(email))
    return { valid: false, suggestion: null, hint: 'Email format is invalid. Example: name@company.com' };

  // Fuzzy-match domain against known providers (threshold 0.80)
  let bestMatch = null;
  let bestScore = 0;
  for (const provider of EMAIL_KNOWN_PROVIDERS) {
    const score = _stringSimilarity(domain.toLowerCase(), provider);
    if (score > bestScore) { bestScore = score; bestMatch = provider; }
  }
  if (bestScore >= 0.80 && bestMatch !== domain.toLowerCase()) {
    const suggestion = `${local}@${bestMatch}`;
    return {
      valid: false,
      suggestion,
      hint: `Did you mean <strong>${suggestion}</strong>?`,
    };
  }

  return { valid: true, suggestion: null, hint: '' };
}

document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('demo-inquiry-form');
  const submitBtn = document.getElementById('demo-submit-btn');
  const submitSpinner = document.getElementById('demo-submit-spinner');
  const submitText = document.getElementById('demo-submit-text');
  
  const nameInput = document.getElementById('inquiry-name');
  const emailInput = document.getElementById('inquiry-email');
  const typeSelect = document.getElementById('inquiry-type-select');
  const productSelect = document.getElementById('inquiry-product-select');
  const messageInput = document.getElementById('inquiry-message');
  
  // Results view elements
  const resultsContainer = document.getElementById('demo-results-container');
  const emptyState = document.getElementById('demo-empty-state');
  const resultStatusBanner = document.getElementById('result-status-banner');
  const resultTypeBadge = document.getElementById('result-type-badge');
  const resultPriorityBadge = document.getElementById('result-priority-badge');
  const resultIntentValue = document.getElementById('result-intent-value');
  const resultProductValue = document.getElementById('result-product-value');
  const resultHumanBadge = document.getElementById('result-human-badge');
  const resultWebhookBadge = document.getElementById('result-webhook-badge');
  const resultRefId = document.getElementById('result-ref-id');
  const resultJsonCode = document.getElementById('result-json-code');
  const pipelineStepsContainer = document.getElementById('pipeline-steps-container');

  // Example prompt buttons
  const promptSalesBtn = document.getElementById('btn-prompt-sales');
  const promptSupportBtn = document.getElementById('btn-prompt-support');
  const promptUrgentBtn = document.getElementById('btn-prompt-urgent');

  if (promptSalesBtn) {
    promptSalesBtn.addEventListener('click', () => {
      nameInput.value = 'Sarah Connor';
      emailInput.value = 'sarah@skynet-defense.com';
      typeSelect.value = 'sales';
      productSelect.value = 'AI Voice Agent';
      messageInput.value = 'I am interested in purchasing your AI Voice Agent. Can I book a demo?';
      messageInput.focus();
    });
  }

  if (promptSupportBtn) {
    promptSupportBtn.addEventListener('click', () => {
      nameInput.value = 'Alex Mercer';
      emailInput.value = 'alex@techstartup.io';
      typeSelect.value = 'support';
      productSelect.value = 'AI Chatbot';
      messageInput.value = 'My AI chatbot is not responding. I need technical support.';
      messageInput.focus();
    });
  }

  if (promptUrgentBtn) {
    promptUrgentBtn.addEventListener('click', () => {
      nameInput.value = 'David Miller';
      emailInput.value = 'david@enterprise-corp.com';
      typeSelect.value = 'support';
      productSelect.value = 'AI Chatbot';
      messageInput.value = 'URGENT: Our production AI Voice Agent and Chatbot are completely down! Customers cannot reach our emergency lines. Escalate immediately!';
      messageInput.focus();
    });
  }

  // Handle Form Submission
  if (form) {
    form.addEventListener('submit', async (e) => {
      e.preventDefault();

      const customerName = nameInput.value.trim() || 'Unknown';
      const email = emailInput.value.trim() || null;
      const message = messageInput.value.trim();

      if (!message || message.length < 3) {
        showToast('Please enter an inquiry message with at least 3 characters.', 'error');
        messageInput.focus();
        return;
      }

      // --- Frontend email validation (before hitting the backend) ---
      const emailVal = emailInput.value.trim();
      if (emailVal) {
        const emailCheck = validateEmailFrontend(emailVal);
        if (!emailCheck.valid) {
          // Show inline error under the email field
          let hintEl = document.getElementById('email-validation-hint');
          if (!hintEl) {
            hintEl = document.createElement('div');
            hintEl.id = 'email-validation-hint';
            hintEl.style.cssText =
              'margin-top:6px; padding:8px 12px; background:#fef2f2; border:1px solid #fca5a5;' +
              'border-radius:6px; font-size:0.825rem; color:#b91c1c; line-height:1.5;';
            emailInput.parentNode.appendChild(hintEl);
          }
          hintEl.innerHTML = emailCheck.hint;
          hintEl.style.display = 'block';
          emailInput.style.borderColor = '#ef4444';
          emailInput.focus();
          showToast(emailCheck.suggestion
            ? `Invalid email – did you mean ${emailCheck.suggestion}?`
            : 'Please enter a valid email address.', 'error');
          return;
        } else {
          // Clear any previous inline error
          const hintEl = document.getElementById('email-validation-hint');
          if (hintEl) hintEl.style.display = 'none';
          emailInput.style.borderColor = '';
        }
      }

      // Enter loading state & lock button against duplicate submissions
      setLoadingState(true);

      try {
        const result = await window.apiService.submitInquiry({
          customer_name: customerName,
          email: email,
          message: message
        });

        // Render confirmed real response
        renderRealResult(result);
        showToast('Inquiry processed and classified successfully!', 'success');
      } catch (err) {
        console.error('Submission failed:', err);
        // Handle structured backend email validation errors
        if (err.structured && err.structured.error === 'invalid_email') {
          const d = err.structured;
          let hintEl = document.getElementById('email-validation-hint');
          if (!hintEl) {
            hintEl = document.createElement('div');
            hintEl.id = 'email-validation-hint';
            hintEl.style.cssText =
              'margin-top:6px; padding:8px 12px; background:#fef2f2; border:1px solid #fca5a5;' +
              'border-radius:6px; font-size:0.825rem; color:#b91c1c; line-height:1.5;';
            emailInput.parentNode.appendChild(hintEl);
          }
          hintEl.innerHTML = d.suggestion
            ? `Did you mean <strong>${d.suggestion}</strong>?`
            : d.hint;
          hintEl.style.display = 'block';
          emailInput.style.borderColor = '#ef4444';
          emailInput.focus();
          showToast(d.suggestion ? `Invalid email – did you mean ${d.suggestion}?` : err.message, 'error');
        } else {
          renderErrorResult(err.message);
          showToast(`Submission failed: ${err.message}`, 'error');
        }
      } finally {
        setLoadingState(false);
      }
    });
  }

  function setLoadingState(isLoading) {
    submitBtn.disabled = isLoading;
    if (isLoading) {
      submitSpinner.style.display = 'inline-block';
      submitText.textContent = 'Classifying & Automating...';
      
      // Update result state preview
      if (emptyState) emptyState.style.display = 'none';
      if (resultsContainer) resultsContainer.style.display = 'block';
      
      resultStatusBanner.className = 'status-banner state-loading';
      resultStatusBanner.innerHTML = `
        <div class="status-banner-header">
          <div class="status-banner-title">
            <span class="status-dot status-dot-active"></span>
            Executing Live Backend Pipeline...
          </div>
          <span class="badge badge-primary">Processing</span>
        </div>
        <p style="font-size: 0.875rem; color: var(--color-text-muted);">
          1. Generating OpenRouter AI classification<br>
          2. Storing record in Supabase database<br>
          3. Dispatching n8n automation webhook
        </p>
      `;
    } else {
      submitSpinner.style.display = 'none';
      submitText.textContent = 'Submit Inquiry to Live Backend';
    }
  }

  function renderRealResult(data) {
    if (emptyState) emptyState.style.display = 'none';
    if (resultsContainer) resultsContainer.style.display = 'block';

    const inquiry = data.customer_inquiry || {};
    const inquiryType = (inquiry.inquiry_type || 'general').toLowerCase();
    const priority = (inquiry.priority || 'medium').toLowerCase();
    const requiresHuman = inquiry.requires_human === true;
    const webhookStatus = (data.webhook_status || 'not_sent').toLowerCase();

    // 1. Status Banner
    resultStatusBanner.className = 'status-banner state-success';
    resultStatusBanner.innerHTML = `
      <div class="status-banner-header">
        <div class="status-banner-title" style="color: #065f46;">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path>
            <polyline points="22 4 12 14.01 9 11.01"></polyline>
          </svg>
          Inquiry Successfully Classified & Stored
        </div>
        <span class="badge badge-success">HTTP 200 OK</span>
      </div>
      <p style="font-size: 0.85rem; color: #047857;">
        ${escapeHtml(data.message || 'Inquiry classified and saved successfully')}
      </p>
    `;

    // 2. Badges & Metrics
    // Type badge
    let typeBadgeClass = 'badge-primary';
    if (inquiryType === 'sales') typeBadgeClass = 'badge-primary';
    else if (inquiryType === 'support') typeBadgeClass = 'badge-warning';
    resultTypeBadge.className = `badge ${typeBadgeClass}`;
    resultTypeBadge.textContent = inquiryType.toUpperCase();

    // Priority badge
    let priorityBadgeClass = 'badge-neutral';
    if (priority === 'high') priorityBadgeClass = 'badge-danger';
    else if (priority === 'medium') priorityBadgeClass = 'badge-warning';
    else if (priority === 'low') priorityBadgeClass = 'badge-success';
    resultPriorityBadge.className = `badge ${priorityBadgeClass}`;
    resultPriorityBadge.textContent = priority.toUpperCase();

    // Intent & Product
    resultIntentValue.textContent = inquiry.customer_intent ? formatIntent(inquiry.customer_intent) : 'N/A';
    resultProductValue.textContent = inquiry.product || 'General / Unspecified';

    // Human Escalation Badge
    if (requiresHuman) {
      resultHumanBadge.className = 'badge badge-danger';
      resultHumanBadge.innerHTML = `
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="12" r="10"></circle>
          <line x1="12" y1="8" x2="12" y2="12"></line>
          <line x1="12" y1="16" x2="12.01" y2="16"></line>
        </svg>
        YES - Human Escalation Required
      `;
    } else {
      resultHumanBadge.className = 'badge badge-success';
      resultHumanBadge.innerHTML = `
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <polyline points="20 6 9 17 4 12"></polyline>
        </svg>
        NO - Autonomous Handling
      `;
    }

    // Webhook Status Badge
    if (webhookStatus === 'sent') {
      resultWebhookBadge.className = 'badge badge-success';
      resultWebhookBadge.textContent = 'SENT TO n8n';
    } else if (webhookStatus === 'failed') {
      resultWebhookBadge.className = 'badge badge-danger';
      resultWebhookBadge.textContent = 'n8n FAILED';
    } else {
      resultWebhookBadge.className = 'badge badge-neutral';
      resultWebhookBadge.textContent = 'NOT SENT';
    }

    // Reference ID
    resultRefId.textContent = inquiry.id ? `#${inquiry.id}` : '#N/A';

    // Pipeline Step Tracker
    if (pipelineStepsContainer) {
      pipelineStepsContainer.innerHTML = `
        <div class="pipeline-step">
          <div class="pipeline-step-icon step-done">✓</div>
          <div class="pipeline-step-content">
            <div class="pipeline-step-name">FastAPI & OpenRouter Classification</div>
            <div class="pipeline-step-detail">Classified as <strong>${escapeHtml(inquiryType)}</strong> with <strong>${escapeHtml(priority)}</strong> priority.</div>
          </div>
        </div>
        <div class="pipeline-step">
          <div class="pipeline-step-icon step-done">✓</div>
          <div class="pipeline-step-content">
            <div class="pipeline-step-name">Supabase Database Persistence</div>
            <div class="pipeline-step-detail">Record stored in <code>customer_inquiries</code> table with ID #${escapeHtml(String(inquiry.id || 'N/A'))}.</div>
          </div>
        </div>
        <div class="pipeline-step">
          <div class="pipeline-step-icon ${webhookStatus === 'sent' ? 'step-done' : 'step-pending'}">
            ${webhookStatus === 'sent' ? '✓' : '•'}
          </div>
          <div class="pipeline-step-content">
            <div class="pipeline-step-name">n8n Automation Dispatch</div>
            <div class="pipeline-step-detail">${webhookStatus === 'sent' ? 'Payload delivered to active n8n webhook successfully.' : 'Webhook dispatch status: ' + webhookStatus}</div>
          </div>
        </div>
        <div class="pipeline-step">
          <div class="pipeline-step-icon step-active">⚡</div>
          <div class="pipeline-step-content">
            <div class="pipeline-step-name">Monday.com & Gmail Automation</div>
            <div class="pipeline-step-detail">Executing in background: creating Monday.com CRM ticket & queuing notification.</div>
          </div>
        </div>
      `;
    }

    // 3. Raw JSON Inspector
    if (resultJsonCode) {
      resultJsonCode.textContent = JSON.stringify(data, null, 2);
    }
  }

  function renderErrorResult(errorMessage) {
    if (emptyState) emptyState.style.display = 'none';
    if (resultsContainer) resultsContainer.style.display = 'block';

    resultStatusBanner.className = 'status-banner state-error';
    resultStatusBanner.innerHTML = `
      <div class="status-banner-header">
        <div class="status-banner-title" style="color: var(--color-danger);">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
            <circle cx="12" cy="12" r="10"></circle>
            <line x1="12" y1="8" x2="12" y2="12"></line>
            <line x1="12" y1="16" x2="12.01" y2="16"></line>
          </svg>
          Backend Request Failed
        </div>
        <span class="badge badge-danger">Error</span>
      </div>
      <p style="font-size: 0.85rem; color: #991b1b; margin-bottom: 0.5rem;">
        ${escapeHtml(errorMessage)}
      </p>
      <p style="font-size: 0.75rem; color: #7f1d1d;">
        Ensure your FastAPI backend is running (<code>python -m uvicorn backend.main:app --reload</code>) and that your .env contains valid API keys.
      </p>
    `;

    resultTypeBadge.className = 'badge badge-neutral';
    resultTypeBadge.textContent = 'ERROR';
    resultPriorityBadge.className = 'badge badge-neutral';
    resultPriorityBadge.textContent = 'N/A';
    resultIntentValue.textContent = 'Submission Failed';
    resultProductValue.textContent = 'None';
    resultHumanBadge.className = 'badge badge-neutral';
    resultHumanBadge.textContent = 'N/A';
    resultWebhookBadge.className = 'badge badge-neutral';
    resultWebhookBadge.textContent = 'FAILED';
    resultRefId.textContent = '—';

    if (resultJsonCode) {
      resultJsonCode.textContent = JSON.stringify({ error: errorMessage }, null, 2);
    }
  }

  function formatIntent(intentStr) {
    return intentStr.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
  }

  function escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }
});
