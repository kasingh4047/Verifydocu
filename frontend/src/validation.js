// Client-side validation mirrors the backend rules; the API remains authoritative.
export const MOBILE_PATTERN = /^(?:\+91)?[6-9][0-9]{9}$/;
export const MOBILE_MESSAGE = 'Enter an Indian 10-digit mobile number, optionally prefixed with +91.';
export const normalizedPhone = (value) => value.replace(/[\s()-]/g, '');
export const today = () => new Date().toISOString().slice(0, 10);
export const isValidEmail = (value) => !value || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());
