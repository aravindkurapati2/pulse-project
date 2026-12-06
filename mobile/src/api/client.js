import { API_BASE_URL } from "../config";

let authHooks = {
  getToken: () => null,
  onUnauthorized: null,
};

export class ApiError extends Error {
  constructor(message, status = 0, errorCode = "ApiError", payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.payload = payload;
  }
}

/**
 * Register token lookup and 401 handler from AuthContext without creating
 * a circular import between client.js and AuthContext.js.
 */
export function setAuthHooks({ getToken, onUnauthorized }) {
  authHooks = {
    getToken: typeof getToken === "function" ? getToken : () => null,
    onUnauthorized:
      typeof onUnauthorized === "function" ? onUnauthorized : null,
  };
}

export async function apiRequest(path, options = {}) {
  const { method = "GET", body, token, auth = false } = options;
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${API_BASE_URL}${normalizedPath}`;

  const headers = {
    Accept: "application/json",
  };

  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const activeToken =
    token !== undefined ? token : auth ? authHooks.getToken() : null;

  if (activeToken) {
    headers.Authorization = `Bearer ${activeToken}`;
  }

  let response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(
      "Unable to reach the Pulse server. Confirm the Flask backend is running and check EXPO_PUBLIC_API_BASE_URL.",
      0,
      "NetworkError"
    );
  }

  let data = null;
  try {
    const rawText = await response.text();
    data = rawText ? JSON.parse(rawText) : null;
  } catch {
    data = null;
  }

  if (!response.ok) {
    if (response.status === 401 && auth && authHooks.onUnauthorized) {
      await authHooks.onUnauthorized();
    }

    const message =
      data?.message ||
      data?.error ||
      `Request failed with status ${response.status}.`;
    const statusCode = data?.status_code || response.status;
    const errorCode = data?.error || "ApiError";

    throw new ApiError(message, statusCode, errorCode, data);
  }

  return data;
}

export function apiGet(path, options = {}) {
  return apiRequest(path, { ...options, method: "GET" });
}

export function apiPost(path, body, options = {}) {
  return apiRequest(path, { ...options, method: "POST", body });
}
