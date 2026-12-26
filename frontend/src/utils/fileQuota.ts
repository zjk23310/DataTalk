export const MAX_UPLOAD_MB = 100;
export const MAX_DATA_TABLES = 20;
export const MAX_SESSION_BYTES = MAX_UPLOAD_MB * 1024 * 1024;

export interface SessionLimits {
  maxFiles: number;
  maxBytes: number;
}

export const DEFAULT_SESSION_LIMITS: SessionLimits = {
  maxFiles: MAX_DATA_TABLES,
  maxBytes: MAX_SESSION_BYTES,
};

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const unitIndex = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** unitIndex;
  const digits = unitIndex === 0 ? 0 : unitIndex === 1 ? 2 : 3;
  return `${Number(value.toFixed(digits))} ${units[unitIndex]}`;
}
