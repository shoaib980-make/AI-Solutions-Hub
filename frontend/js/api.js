/**
 * AI Solutions Hub - API Client
 * Wraps all FastAPI backend calls with strict validation, error catching, and network resilience.
 */
class ApiService {
  constructor() {
    this.baseUrl = CONFIG.getApiBaseUrl();
  }

  setBaseUrl(url) {
    this.baseUrl = url.replace(/\/+$/, '');
  }

  /**
   * Check backend health and Supabase connection
   */
  async checkBackendHealth() {
    try {
      const response = await fetch(`${this.baseUrl}${CONFIG.ENDPOINTS.HEALTH}`, {
        method: 'GET',
        headers: { 'Accept': 'application/json' }
      });
      if (!response.ok) throw new Error(`HTTP Error ${response.status}`);
      return await response.json();
    } catch (err) {
      console.warn('Backend health check warning:', err.message);
      return { status: 'offline', error: err.message };
    }
  }

  /**
   * Check Supabase vector database connectivity
   */
  async checkSupabaseHealth() {
    try {
      const response = await fetch(`${this.baseUrl}${CONFIG.ENDPOINTS.SUPABASE_HEALTH}`, {
        method: 'GET',
        headers: { 'Accept': 'application/json' }
      });
      if (!response.ok) throw new Error(`HTTP Error ${response.status}`);
      return await response.json();
    } catch (err) {
      console.warn('Supabase health check warning:', err.message);
      return { status: 'disconnected', error: err.message };
    }
  }

  /**
   * Submit Customer Inquiry to existing FastAPI /inquiry endpoint
   * Request payload: { customer_name: string, email: string | null, message: string }
   */
  async submitInquiry(payload) {
    const url = `${this.baseUrl}${CONFIG.ENDPOINTS.INQUIRY}`;
    
    // Strict client payload validation matching CustomerInquiry schema
    if (!payload.message || payload.message.trim().length < 3) {
      throw new Error('Message must be at least 3 characters long.');
    }

    const requestBody = {
      customer_name: (payload.customer_name && payload.customer_name.trim()) ? payload.customer_name.trim() : 'Unknown',
      email: (payload.email && payload.email.trim()) ? payload.email.trim() : null,
      message: payload.message.trim()
    };

    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify(requestBody)
    });

    if (!response.ok) {
      let errorDetail = `Server responded with status ${response.status}`;
      try {
        const errorJson = await response.json();
        if (errorJson && errorJson.detail) {
          if (typeof errorJson.detail === 'string') {
            errorDetail = errorJson.detail;
          } else if (typeof errorJson.detail === 'object') {
            // Structured 422 error from backend (e.g. email validation)
            const d = errorJson.detail;
            errorDetail = d.hint || d.message || JSON.stringify(d);
            // Attach structured info so callers can inspect it
            const err = new Error(errorDetail);
            err.structured = d;
            throw err;
          } else {
            errorDetail = JSON.stringify(errorJson.detail);
          }
        }
      } catch (innerErr) {
        if (innerErr.structured) throw innerErr; // re-throw structured
        // Response was not JSON
      }
      throw new Error(errorDetail);
    }

    return await response.json();
  }

  /**
   * Submit RAG Question to existing FastAPI /ask endpoint
   * Request payload: { question: string }
   */
  async askKnowledgeBase(question) {
    const url = `${this.baseUrl}${CONFIG.ENDPOINTS.ASK}`;
    
    if (!question || question.trim().length < 3) {
      throw new Error('Question must be at least 3 characters long.');
    }

    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify({ question: question.trim() })
    });

    if (!response.ok) {
      let errorDetail = `Query failed (${response.status})`;
      try {
        const errorJson = await response.json();
        if (errorJson && errorJson.detail) {
          errorDetail = errorJson.detail;
        }
      } catch {}
      throw new Error(errorDetail);
    }

    return await response.json();
  }
}

window.apiService = new ApiService();
