/**
 * AI Solutions Hub - Main Application Script
 * Navigation, Smooth Scroll, Health Status Monitor, Contact Form, Toast System
 */

// Toast notification helper
function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const toast = document.createElement('div');
  toast.className = `toast toast-${type}`;
  
  let iconSvg = '';
  if (type === 'success') {
    iconSvg = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2.5"><polyline points="20 6 9 17 4 12"></polyline></svg>`;
  } else if (type === 'error') {
    iconSvg = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#ef4444" stroke-width="2.5"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>`;
  } else {
    iconSvg = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#0284c7" stroke-width="2.5"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>`;
  }

  toast.innerHTML = `${iconSvg}<span>${message}</span>`;
  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateY(10px)';
    toast.style.transition = 'all 0.3s ease-out';
    setTimeout(() => toast.remove(), 300);
  }, 4000);
}

document.addEventListener('DOMContentLoaded', () => {
  // Mobile menu toggle
  const mobileToggle = document.getElementById('mobile-menu-toggle');
  const navMenu = document.getElementById('nav-menu');

  if (mobileToggle && navMenu) {
    mobileToggle.addEventListener('click', () => {
      navMenu.classList.toggle('is-open');
    });

    // Close menu when clicking any nav link
    navMenu.querySelectorAll('.nav-link').forEach(link => {
      link.addEventListener('click', () => {
        navMenu.classList.remove('is-open');
      });
    });
  }

  // Active navigation highlight on scroll
  const sections = document.querySelectorAll('section[id]');
  window.addEventListener('scroll', () => {
    const scrollY = window.pageYOffset + 120;
    sections.forEach(current => {
      const sectionHeight = current.offsetHeight;
      const sectionTop = current.offsetTop;
      const sectionId = current.getAttribute('id');
      const navItem = document.querySelector(`.nav-menu a[href*="${sectionId}"]`);
      if (navItem) {
        if (scrollY > sectionTop && scrollY <= sectionTop + sectionHeight) {
          navItem.classList.add('active');
        } else {
          navItem.classList.remove('active');
        }
      }
    });
  });

  // Backend Health Status Check
  const healthBadge = document.getElementById('backend-status-badge');
  async function verifyBackendStatus() {
    if (!healthBadge) return;
    try {
      const res = await window.apiService.checkBackendHealth();
      if (res.status === 'healthy') {
        healthBadge.className = 'badge badge-success';
        healthBadge.innerHTML = `<span class="status-dot status-dot-active"></span> Backend Online`;
      } else {
        healthBadge.className = 'badge badge-warning';
        healthBadge.innerHTML = `<span class="status-dot" style="background:#f59e0b"></span> Backend Unavailable`;
      }
    } catch {
      healthBadge.className = 'badge badge-danger';
      healthBadge.innerHTML = `<span class="status-dot" style="background:#ef4444"></span> Backend Offline`;
    }
  }
  verifyBackendStatus();

  // Contact / Book a Demo form handling
  const contactForm = document.getElementById('contact-demo-form');
  if (contactForm) {
    contactForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const name = document.getElementById('contact-name').value.trim();
      const email = document.getElementById('contact-email').value.trim();
      const company = document.getElementById('contact-company').value.trim();
      const notes = document.getElementById('contact-notes').value.trim();
      const submitBtn = contactForm.querySelector('button[type="submit"]');

      if (!name || !email) {
        showToast('Please provide your name and email.', 'error');
        return;
      }

      // Frontend email validation
      if (email && typeof validateEmailFrontend === 'function') {
        const emailCheck = validateEmailFrontend(email);
        if (!emailCheck.valid) {
          const emailInput = document.getElementById('contact-email');
          let hintEl = document.getElementById('contact-email-hint');
          if (!hintEl) {
            hintEl = document.createElement('div');
            hintEl.id = 'contact-email-hint';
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
          const hintEl = document.getElementById('contact-email-hint');
          if (hintEl) hintEl.style.display = 'none';
          document.getElementById('contact-email').style.borderColor = '';
        }
      }

      submitBtn.disabled = true;
      submitBtn.textContent = 'Submitting Request...';

      try {
        // Submit using the existing /inquiry endpoint as a high-value sales demo inquiry!
        const messageBody = `[DEMO REQUEST] Company: ${company || 'Not Specified'}. Requirements: ${notes || 'General Enterprise Demo Request'}`;
        
        const result = await window.apiService.submitInquiry({
          customer_name: name,
          email: email,
          message: messageBody
        });

        showToast('Demo request received! Our sales team and automation workflows have been triggered.', 'success');
        contactForm.reset();
        
        // Show confirmation alert
        const alertBox = document.getElementById('contact-success-alert');
        if (alertBox) {
          alertBox.style.display = 'block';
          alertBox.innerHTML = `
            <strong>Demo Request Confirmed (#${result.customer_inquiry?.id || 'OK'})</strong><br>
            Thank you, ${name}. Your inquiry has been routed through our FastAPI backend to Monday.com and n8n.
          `;
        }
      } catch (err) {
        showToast(`Request submission error: ${err.message}`, 'error');
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = 'Request Personalized Demo';
      }
    });
  }
});
