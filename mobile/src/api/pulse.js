import { apiGet, apiPost } from "./client";

export function fetchWallet() {
  return apiGet("/wallet", { auth: true });
}

export function topUpWallet(amount) {
  return apiPost("/wallet/topups", { amount }, { auth: true });
}

export function fetchWalletTransactions() {
  return apiGet("/wallet/transactions", { auth: true });
}

export function startCall(listenerId) {
  return apiPost("/calls", { listener_id: listenerId }, { auth: true });
}

export function sendCallHeartbeat(callId) {
  return apiPost(
    `/calls/${encodeURIComponent(callId)}/heartbeat`,
    undefined,
    { auth: true }
  );
}

export function endCall(callId) {
  return apiPost(`/calls/${encodeURIComponent(callId)}/end`, undefined, {
    auth: true,
  });
}
