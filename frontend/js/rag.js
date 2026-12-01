/**
 * AI Solutions Hub - RAG Knowledge Base Explorer
 * Allows visitors to query the company knowledge base using vector similarity and OpenRouter.
 */

document.addEventListener('DOMContentLoaded', () => {
  const ragForm = document.getElementById('rag-query-form');
  const ragInput = document.getElementById('rag-question-input');
  const ragSubmitBtn = document.getElementById('rag-submit-btn');
  const ragAnswerBox = document.getElementById('rag-answer-box');
  const ragAnswerText = document.getElementById('rag-answer-text');
  const ragSourcesList = document.getElementById('rag-sources-list');
  const ragLoading = document.getElementById('rag-loading-state');

  // Quick question suggestions
  const qBtn1 = document.getElementById('btn-rag-q1');
  const qBtn2 = document.getElementById('btn-rag-q2');
  const qBtn3 = document.getElementById('btn-rag-q3');

  if (qBtn1) {
    qBtn1.addEventListener('click', () => {
      ragInput.value = 'How much does the AI Voice Agent cost?';
      ragForm.requestSubmit();
    });
  }

  if (qBtn2) {
    qBtn2.addEventListener('click', () => {
      ragInput.value = 'What features are included in the AI Chatbot?';
      ragForm.requestSubmit();
    });
  }

  if (qBtn3) {
    qBtn3.addEventListener('click', () => {
      ragInput.value = 'How does your urgent support escalation process work?';
      ragForm.requestSubmit();
    });
  }

  if (ragForm) {
    ragForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const question = ragInput.value.trim();
      if (!question || question.length < 3) {
        showToast('Please enter a question with at least 3 characters.', 'error');
        return;
      }

      ragSubmitBtn.disabled = true;
      ragLoading.style.display = 'block';
      ragAnswerBox.style.display = 'none';

      try {
        const result = await window.apiService.askKnowledgeBase(question);
        
        ragAnswerText.textContent = result.answer;
        
        if (ragSourcesList) {
          ragSourcesList.innerHTML = '';
          const details = result.source_details || [];
          if (details.length > 0) {
            details.forEach((item, idx) => {
              const li = document.createElement('li');
              li.style.fontSize = '0.8rem';
              li.style.color = 'var(--color-text-muted)';
              li.style.marginBottom = '0.45rem';
              const simPercent = item.similarity ? Math.round(item.similarity * 100) : null;
              const simBadge = simPercent ? `<span style="display:inline-block; padding:1px 6px; border-radius:4px; font-size:0.7rem; font-weight:600; background:#e0f2fe; color:#0369a1; margin-right:6px;">${simPercent}% Match</span>` : '';
              li.innerHTML = `${simBadge}<strong>Source ${idx + 1}:</strong> "${escapeHtml(item.content)}"`;
              ragSourcesList.appendChild(li);
            });
          } else {
            (result.sources || []).forEach((src, idx) => {
              const li = document.createElement('li');
              li.style.fontSize = '0.8rem';
              li.style.color = 'var(--color-text-muted)';
              li.style.marginBottom = '0.35rem';
              li.innerHTML = `<strong>Source ${idx + 1}:</strong> "${escapeHtml(src)}"`;
              ragSourcesList.appendChild(li);
            });
          }
        }

        ragAnswerBox.style.display = 'block';
      } catch (err) {
        console.error('RAG query failed:', err);
        showToast(`RAG search error: ${err.message}`, 'error');
      } finally {
        ragSubmitBtn.disabled = false;
        ragLoading.style.display = 'none';
      }
    });
  }

  function escapeHtml(str) {
    if (!str) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }
});
