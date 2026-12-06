import { useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { endCall, sendCallHeartbeat } from "../src/api/pulse";
import { useAuth } from "../src/context/AuthContext";

const HEARTBEAT_INTERVAL_MS = 15000;

function formatDuration(totalSeconds) {
  const safe = Math.max(0, Number(totalSeconds) || 0);
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function formatPaiseAsRupees(paise) {
  const num = Number(paise ?? 0);
  return `₹${Number.isFinite(num) ? (num / 100).toFixed(2) : "0.00"}`;
}

export default function CallScreen() {
  const { isAuthenticated } = useAuth();
  const router = useRouter();
  const params = useLocalSearchParams();

  const callId = typeof params.callId === "string" ? params.callId : "";
  const listenerName =
    typeof params.listenerName === "string" ? params.listenerName : "Asha";
  const listenerId =
    typeof params.listenerId === "string" ? params.listenerId : "listener_asha";

  const [callStatus, setCallStatus] = useState(
    typeof params.status === "string" ? params.status : "active"
  );
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [billedMinutes, setBilledMinutes] = useState(
    Number(params.billedMinutes ?? 1) || 1
  );
  const [totalChargedPaise, setTotalChargedPaise] = useState(
    Number(params.totalChargedPaise ?? 100) || 0
  );
  const [balancePaise, setBalancePaise] = useState(
    Number(params.balancePaise ?? 0) || 0
  );
  const [endReason, setEndReason] = useState("");
  const [lastSyncedAt, setLastSyncedAt] = useState(
    typeof params.lastHeartbeatAt === "string" ? params.lastHeartbeatAt : ""
  );

  const [isEnding, setIsEnding] = useState(false);
  const [isSyncing, setIsSyncing] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");

  const intervalRef = useRef(null);
  const isMountedRef = useRef(true);
  const heartbeatInFlightRef = useRef(false);
  const endingInFlightRef = useRef(false);
  const callEndedRef = useRef(callStatus === "ended");

  const clearHeartbeatTimer = useCallback(() => {
    if (intervalRef.current !== null) {
      clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
  }, []);

  const applyServerSnapshot = useCallback((data, fallbackReason = "") => {
    if (!data) return;
    if (typeof data.elapsed_seconds === "number") {
      setElapsedSeconds(data.elapsed_seconds);
    }
    if (typeof data.billed_minutes === "number") {
      setBilledMinutes(data.billed_minutes);
    }
    if (typeof data.total_charged_paise === "number") {
      setTotalChargedPaise(data.total_charged_paise);
    }
    if (typeof data.balance_paise === "number") {
      setBalancePaise(data.balance_paise);
    }
    if (data.last_heartbeat_at) {
      setLastSyncedAt(data.last_heartbeat_at);
    }
    if (data.status === "ended" || data.auto_ended) {
      callEndedRef.current = true;
      setCallStatus("ended");
      if (data.end_reason) {
        setEndReason(data.end_reason);
      } else if (fallbackReason) {
        setEndReason(fallbackReason);
      }
    }
  }, []);

  const runHeartbeat = useCallback(async () => {
    if (
      !callId ||
      callEndedRef.current ||
      heartbeatInFlightRef.current ||
      endingInFlightRef.current
    ) {
      return;
    }

    heartbeatInFlightRef.current = true;
    if (isMountedRef.current) {
      setIsSyncing(true);
    }

    try {
      const data = await sendCallHeartbeat(callId);
      if (!isMountedRef.current) return;

      setErrorMessage("");
      applyServerSnapshot(data);

      if (data?.auto_ended || data?.status === "ended") {
        clearHeartbeatTimer();
      }
    } catch (err) {
      if (!isMountedRef.current) return;
      if (err.status === 409) {
        // Call was already ended on the server; stop heartbeats cleanly.
        callEndedRef.current = true;
        setCallStatus("ended");
        clearHeartbeatTimer();
      } else {
        // Do not alter billed minutes or wallet balance locally on network error.
        setErrorMessage(
          err.message ||
            "Heartbeat sync failed due to a network error. Will retry shortly."
        );
      }
    } finally {
      heartbeatInFlightRef.current = false;
      if (isMountedRef.current) {
        setIsSyncing(false);
      }
    }
  }, [applyServerSnapshot, callId, clearHeartbeatTimer]);

  useEffect(() => {
    isMountedRef.current = true;

    if (!isAuthenticated || !callId || callEndedRef.current) {
      return () => {
        isMountedRef.current = false;
        clearHeartbeatTimer();
      };
    }

    intervalRef.current = setInterval(() => {
      runHeartbeat();
    }, HEARTBEAT_INTERVAL_MS);

    return () => {
      isMountedRef.current = false;
      clearHeartbeatTimer();
    };
  }, [callId, clearHeartbeatTimer, isAuthenticated, runHeartbeat]);

  if (!isAuthenticated) {
    return null;
  }

  if (!callId) {
    return (
      <SafeAreaView style={styles.safeArea}>
        <View style={styles.centerContainer}>
          <View style={styles.card}>
            <Text style={styles.title}>No Active Call</Text>
            <Text style={styles.subtitle}>
              Start a call from the Home screen to connect with Asha.
            </Text>
            <Pressable
              style={styles.primaryButton}
              onPress={() => router.replace("/home")}
            >
              <Text style={styles.primaryButtonText}>Back to Home</Text>
            </Pressable>
          </View>
        </View>
      </SafeAreaView>
    );
  }

  async function handleEndCall() {
    if (callEndedRef.current || endingInFlightRef.current) {
      return;
    }

    clearHeartbeatTimer();
    endingInFlightRef.current = true;
    setIsEnding(true);
    setErrorMessage("");

    try {
      const data = await endCall(callId);
      if (!isMountedRef.current) return;
      applyServerSnapshot(data, "ended_by_user");
    } catch (err) {
      if (!isMountedRef.current) return;
      setErrorMessage(err.message || "Could not end the call. Please try again.");
      if (!callEndedRef.current && intervalRef.current === null) {
        intervalRef.current = setInterval(() => {
          runHeartbeat();
        }, HEARTBEAT_INTERVAL_MS);
      }
    } finally {
      endingInFlightRef.current = false;
      if (isMountedRef.current) {
        setIsEnding(false);
      }
    }
  }

  const isEnded = callStatus === "ended";
  const endReasonText =
    endReason === "insufficient_balance"
      ? "Call ended automatically because your wallet balance ran out for the next minute."
      : "Call ended.";

  return (
    <SafeAreaView style={styles.safeArea} edges={["bottom", "left", "right"]}>
      <ScrollView contentContainerStyle={styles.scrollContent}>
        <View style={styles.card}>
          <View style={styles.topRow}>
            <View
              style={[
                styles.statusBadge,
                isEnded ? styles.endedBadge : styles.activeBadge,
              ]}
            >
              <Text
                style={[
                  styles.statusText,
                  isEnded ? styles.endedText : styles.activeText,
                ]}
              >
                {isEnded ? "Call Ended" : "Call Active"}
              </Text>
            </View>
            {isSyncing ? (
              <Text style={styles.syncingLabel}>Syncing billing...</Text>
            ) : null}
          </View>

          <View style={styles.listenerHeader}>
            <View style={styles.avatarCircle}>
              <Text style={styles.avatarInitial}>
                {listenerName.charAt(0).toUpperCase()}
              </Text>
            </View>
            <Text style={styles.listenerName}>{listenerName}</Text>
            <Text style={styles.listenerSub}>ID: {listenerId}</Text>
          </View>

          <View style={styles.timerBox}>
            <Text style={styles.timerLabel}>Server Elapsed Duration</Text>
            <Text style={styles.timerValue}>{formatDuration(elapsedSeconds)}</Text>
            <Text style={styles.timerSub}>
              {elapsedSeconds}s reported • Heartbeat every 15s
            </Text>
          </View>

          <View style={styles.statsGrid}>
            <View style={styles.statCard}>
              <Text style={styles.statLabel}>Billed Minutes</Text>
              <Text style={styles.statValue}>{billedMinutes}</Text>
            </View>
            <View style={styles.statCard}>
              <Text style={styles.statLabel}>Total Charged</Text>
              <Text style={styles.statValue}>
                {formatPaiseAsRupees(totalChargedPaise)}
              </Text>
            </View>
          </View>

          <View style={styles.balanceBanner}>
            <Text style={styles.balanceLabel}>Current Wallet Balance</Text>
            <Text style={styles.balanceValue}>
              {formatPaiseAsRupees(balancePaise)}
            </Text>
            <Text style={styles.balancePaise}>{balancePaise} paise</Text>
          </View>

          {lastSyncedAt ? (
            <Text style={styles.syncTime}>
              Last server sync: {new Date(lastSyncedAt).toLocaleTimeString()}
            </Text>
          ) : null}

          {errorMessage ? (
            <View style={styles.errorBox}>
              <Text style={styles.errorText}>{errorMessage}</Text>
            </View>
          ) : null}

          {isEnded ? (
            <View style={styles.endedSummaryBox}>
              <Text style={styles.endedSummaryTitle}>Summary</Text>
              <Text style={styles.endedSummaryReason}>{endReasonText}</Text>
              <Pressable
                style={({ pressed }) => [
                  styles.primaryButton,
                  pressed && styles.buttonPressed,
                ]}
                onPress={() => router.replace("/home")}
              >
                <Text style={styles.primaryButtonText}>Back to Home</Text>
              </Pressable>
            </View>
          ) : (
            <Pressable
              style={({ pressed }) => [
                styles.endCallButton,
                isEnding && styles.buttonDisabled,
                pressed && !isEnding && styles.buttonPressed,
              ]}
              onPress={handleEndCall}
              disabled={isEnding}
            >
              {isEnding ? (
                <ActivityIndicator color="#FFFFFF" />
              ) : (
                <Text style={styles.endCallButtonText}>End Call</Text>
              )}
            </Pressable>
          )}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: "#F8FAFC",
  },
  centerContainer: {
    flex: 1,
    justifyContent: "center",
    padding: 24,
  },
  scrollContent: {
    flexGrow: 1,
    justifyContent: "center",
    padding: 20,
  },
  card: {
    backgroundColor: "#FFFFFF",
    borderRadius: 20,
    padding: 22,
    borderWidth: 1,
    borderColor: "#E2E8F0",
    shadowColor: "#0F172A",
    shadowOpacity: 0.05,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 4 },
    elevation: 2,
  },
  topRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginBottom: 16,
  },
  statusBadge: {
    borderRadius: 999,
    paddingHorizontal: 12,
    paddingVertical: 5,
  },
  activeBadge: {
    backgroundColor: "#DCFCE7",
  },
  endedBadge: {
    backgroundColor: "#FEF3C7",
  },
  statusText: {
    fontSize: 12,
    fontWeight: "700",
  },
  activeText: {
    color: "#15803D",
  },
  endedText: {
    color: "#B45309",
  },
  syncingLabel: {
    fontSize: 12,
    color: "#4F46E5",
    fontWeight: "600",
  },
  listenerHeader: {
    alignItems: "center",
    marginBottom: 20,
  },
  avatarCircle: {
    width: 72,
    height: 72,
    borderRadius: 36,
    backgroundColor: "#4F46E5",
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 10,
  },
  avatarInitial: {
    color: "#FFFFFF",
    fontSize: 30,
    fontWeight: "700",
  },
  listenerName: {
    fontSize: 24,
    fontWeight: "700",
    color: "#0F172A",
  },
  listenerSub: {
    fontSize: 13,
    color: "#64748B",
    marginTop: 2,
  },
  timerBox: {
    backgroundColor: "#F8FAFC",
    borderRadius: 14,
    padding: 16,
    alignItems: "center",
    borderWidth: 1,
    borderColor: "#E2E8F0",
    marginBottom: 14,
  },
  timerLabel: {
    fontSize: 12,
    fontWeight: "600",
    color: "#64748B",
    textTransform: "uppercase",
    letterSpacing: 0.6,
  },
  timerValue: {
    fontSize: 36,
    fontWeight: "700",
    color: "#0F172A",
    marginVertical: 4,
  },
  timerSub: {
    fontSize: 12,
    color: "#64748B",
  },
  statsGrid: {
    flexDirection: "row",
    gap: 12,
    marginBottom: 12,
  },
  statCard: {
    flex: 1,
    backgroundColor: "#F8FAFC",
    borderRadius: 12,
    padding: 14,
    borderWidth: 1,
    borderColor: "#E2E8F0",
  },
  statLabel: {
    fontSize: 12,
    color: "#64748B",
    fontWeight: "600",
    marginBottom: 4,
  },
  statValue: {
    fontSize: 20,
    fontWeight: "700",
    color: "#0F172A",
  },
  balanceBanner: {
    backgroundColor: "#EEF2FF",
    borderRadius: 14,
    padding: 14,
    borderWidth: 1,
    borderColor: "#C7D2FE",
    marginBottom: 10,
  },
  balanceLabel: {
    fontSize: 12,
    fontWeight: "600",
    color: "#4338CA",
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  balanceValue: {
    fontSize: 24,
    fontWeight: "700",
    color: "#1E1B4B",
    marginTop: 2,
  },
  balancePaise: {
    fontSize: 12,
    color: "#4338CA",
    marginTop: 2,
  },
  syncTime: {
    textAlign: "center",
    fontSize: 12,
    color: "#64748B",
    marginBottom: 14,
  },
  errorBox: {
    backgroundColor: "#FEF2F2",
    borderRadius: 10,
    padding: 12,
    borderWidth: 1,
    borderColor: "#FECACA",
    marginBottom: 14,
  },
  errorText: {
    color: "#B91C1C",
    fontSize: 13,
    lineHeight: 18,
  },
  endedSummaryBox: {
    backgroundColor: "#FFFBEB",
    borderRadius: 14,
    padding: 16,
    borderWidth: 1,
    borderColor: "#FDE68A",
  },
  endedSummaryTitle: {
    fontSize: 15,
    fontWeight: "700",
    color: "#92400E",
    marginBottom: 4,
  },
  endedSummaryReason: {
    fontSize: 14,
    color: "#78350F",
    lineHeight: 20,
    marginBottom: 14,
  },
  primaryButton: {
    backgroundColor: "#4F46E5",
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: "center",
    justifyContent: "center",
  },
  primaryButtonText: {
    color: "#FFFFFF",
    fontSize: 16,
    fontWeight: "600",
  },
  endCallButton: {
    backgroundColor: "#DC2626",
    borderRadius: 12,
    paddingVertical: 15,
    alignItems: "center",
    justifyContent: "center",
  },
  endCallButtonText: {
    color: "#FFFFFF",
    fontSize: 16,
    fontWeight: "700",
  },
  title: {
    fontSize: 22,
    fontWeight: "700",
    color: "#0F172A",
    marginBottom: 8,
  },
  subtitle: {
    fontSize: 14,
    color: "#475569",
    marginBottom: 18,
    lineHeight: 20,
  },
  buttonDisabled: {
    opacity: 0.6,
  },
  buttonPressed: {
    opacity: 0.85,
  },
});
