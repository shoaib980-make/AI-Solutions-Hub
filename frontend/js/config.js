/**
 * AI Solutions Hub - API Configuration
 * Supports local development, custom host, or same-origin deployment.
 */
const CONFIG = {
  // If running on localhost on a different port or file://, default to FastAPI port 8000
  getApiBaseUrl: () => {
    if (window.API_BASE_OVERRIDE) {
      return window.API_BASE_OVERRIDE;
    }
    const origin = window.location.origin;
    if (origin.startsWith('http://localhost:8000') || origin.startsWith('http://127.0.0.1:8000')) {
      return '';
    }
    // Default fallback to local FastAPI server
    return 'http://127.0.0.1:8000';
  },
  
  ENDPOINTS: {
    INQUIRY: '/inquiry',
    ASK: '/ask',
    HEALTH: '/health',
    SUPABASE_HEALTH: '/supabase-health'
  }
};
