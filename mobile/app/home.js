import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useRef, useState } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import {
  fetchWallet,
  fetchWalletTransactions,
  startCall,
  topUpWallet,
} from "../src/api/pulse";
import { useAuth } from "../src/context/AuthContext";

const LISTENER_ASHA = {
  id: "listener_asha",
  name: "Asha",
};

const VALID_AMOUNT_REGEX = /^\d+(\.\d{1,2})?$/;

function formatRupees(value) {
  const num = Number(value ?? 0);
  return `₹${Number.isFinite(num) ? num.toFixed(2) : "0.00"}`;
}

function formatTimestamp(isoString) {
  if (!isoString) return "";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return isoString;
  return parsed.toLocaleString();
}

export default function HomeScreen() {
  const { user, isAuthenticated, logout } = useAuth();
  const router = useRouter();

  const [wallet, setWallet] = useState(null);
  const [transactions, setTransactions] = useState([]);
  const [isLoadingWallet, setIsLoadingWallet] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const [customAmount, setCustomAmount] = useState("");
  const [isToppingUp, setIsToppingUp] = useState(false);
  const [walletError, setWalletError] = useState("");
  const [walletSuccess, setWalletSuccess] = useState("");

  const [isStartingCall, setIsStartingCall] = useState(false);
  const [callError, setCallError] = useState("");
  const [isLoggingOut, setIsLoggingOut] = useState(false);

  const startingCallRef = useRef(false);
  const toppingUpRef = useRef(false);
  const hasLoadedWalletRef = useRef(false);

  const loadWalletData = useCallback(async ({ showSpinner = false } = {}) => {
    if (showSpinner) {
      setIsLoadingWallet(true);
    }
    setWalletError("");
    try {
      const [walletData, txData] = await Promise.all([
        fetchWallet(),
        fetchWalletTransactions(),
      ]);
      hasLoadedWalletRef.current = true;
      setWallet(walletData);
      setTransactions(Array.isArray(txData?.transactions) ? txData.transactions : []);
    } catch (err) {
      setWalletError(err.message || "Could not load wallet data.");
    } finally {
      setIsLoadingWallet(false);
      setIsRefreshing(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      if (!isAuthenticated) return;
      loadWalletData({ showSpinner: !hasLoadedWalletRef.current });
    }, [isAuthenticated, loadWalletData])
  );

  if (!isAuthenticated) {
    return null;
  }

  async function handleRefresh() {
    setIsRefreshing(true);
    setWalletSuccess("");
    await loadWalletData();
  }

  async function handleTopUp(amountValue) {
    if (toppingUpRef.current) return;

    setWalletError("");
    setWalletSuccess("");

    const parsedAmount = Number(amountValue);
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setWalletError("Enter a valid positive amount in rupees.");
      return;
    }

    toppingUpRef.current = true;
    setIsToppingUp(true);
    try {
      const result = await topUpWallet(parsedAmount);
      await loadWalletData();
      setCustomAmount("");
      setWalletSuccess(
        `Added ${formatRupees(parsedAmount)}. Balance: ${formatRupees(
          result?.balance_rupees
        )}.`
      );
    } catch (err) {
      setWalletError(err.message || "Top-up failed.");
    } finally {
      toppingUpRef.current = false;
      setIsToppingUp(false);
    }
  }

  function handleCustomTopUp() {
    const trimmed = customAmount.trim();
    if (!trimmed || !VALID_AMOUNT_REGEX.test(trimmed)) {
      setWalletSuccess("");
      setWalletError("Enter a valid amount with up to 2 decimal places (e.g., 10 or 12.50).");
      return;
    }
    handleTopUp(Number(trimmed));
  }

  async function handleStartCall() {
    if (startingCallRef.current) return;

    setCallError("");
    startingCallRef.current = true;
    setIsStartingCall(true);

    try {
      const callData = await startCall(LISTENER_ASHA.id);
      router.push({
        pathname: "/call",
        params: {
          callId: callData.call_id,
          listenerId: callData.listener?.id || LISTENER_ASHA.id,
          listenerName: callData.listener?.name || LISTENER_ASHA.name,
          status: callData.status || "active",
          startedAt: callData.started_at || "",
          lastHeartbeatAt: callData.last_heartbeat_at || "",
          billedMinutes: String(callData.billed_minutes ?? 1),
          totalChargedPaise: String(callData.total_charged_paise ?? 100),
          balancePaise: String(callData.balance_paise ?? 0),
          balanceRupees: String(callData.balance_rupees ?? 0),
        },
      });
    } catch (err) {
      setCallError(err.message || "Unable to start call.");
    } finally {
      startingCallRef.current = false;
      setIsStartingCall(false);
    }
  }

  async function handleLogout() {
    setIsLoggingOut(true);
    try {
      await logout();
    } finally {
      setIsLoggingOut(false);
    }
  }

  const isActionBusy = isToppingUp || isStartingCall || isLoggingOut;

  return (
    <SafeAreaView style={styles.safeArea} edges={["bottom", "left", "right"]}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          keyboardShouldPersistTaps="handled"
          refreshControl={
            <RefreshControl
              refreshing={isRefreshing}
              onRefresh={handleRefresh}
              tintColor="#4F46E5"
            />
          }
        >
          {/* Header Card */}
          <View style={styles.headerRow}>
            <View style={styles.headerTextWrap}>
              <Text style={styles.heading}>Pulse</Text>
              <Text style={styles.welcome}>
                Welcome, {user?.phone || "Authenticated Caller"}
              </Text>
            </View>
            <Pressable
              style={({ pressed }) => [
                styles.logoutButton,
                isLoggingOut && styles.buttonDisabled,
                pressed && !isLoggingOut && styles.buttonPressed,
              ]}
              onPress={handleLogout}
              disabled={isLoggingOut}
            >
              {isLoggingOut ? (
                <ActivityIndicator size="small" color="#4338CA" />
              ) : (
                <Text style={styles.logoutText}>Log Out</Text>
              )}
            </Pressable>
          </View>

          {/* Wallet Card */}
          <View style={styles.card}>
            <View style={styles.cardHeader}>
              <Text style={styles.cardTitle}>Wallet Balance</Text>
              <Pressable
                style={({ pressed }) => [
                  styles.refreshPill,
                  (isLoadingWallet || isRefreshing) && styles.buttonDisabled,
                  pressed && styles.buttonPressed,
                ]}
                onPress={handleRefresh}
                disabled={isLoadingWallet || isRefreshing}
              >
                <Text style={styles.refreshText}>
                  {isRefreshing ? "Refreshing..." : "Refresh"}
                </Text>
              </Pressable>
            </View>

            {isLoadingWallet && wallet === null ? (
              <View style={styles.walletLoadingRow}>
                <ActivityIndicator color="#4F46E5" />
                <Text style={styles.mutedText}>Loading wallet...</Text>
              </View>
            ) : (
              <View style={styles.balanceBlock}>
                <Text style={styles.balanceAmount}>
                  {formatRupees(wallet?.balance_rupees ?? 0)}
                </Text>
                <Text style={styles.balanceSubtext}>
                  {wallet?.balance_paise ?? 0} paise • {wallet?.currency || "INR"}
                </Text>
              </View>
            )}

            <View style={styles.divider} />

            <Text style={styles.sectionLabel}>Mock Top-Up</Text>
            <Pressable
              style={({ pressed }) => [
                styles.primaryButton,
                isActionBusy && styles.buttonDisabled,
                pressed && !isActionBusy && styles.buttonPressed,
              ]}
              onPress={() => handleTopUp(5)}
              disabled={isActionBusy}
            >
              {isToppingUp ? (
                <ActivityIndicator color="#FFFFFF" />
              ) : (
                <Text style={styles.primaryButtonText}>Quick Top-Up +₹5</Text>
              )}
            </Pressable>

            <View style={styles.customTopUpRow}>
              <TextInput
                style={[styles.amountInput, isActionBusy && styles.inputDisabled]}
                value={customAmount}
                onChangeText={setCustomAmount}
                placeholder="Custom ₹ (e.g. 10)"
                placeholderTextColor="#9CA3AF"
                keyboardType="decimal-pad"
                editable={!isActionBusy}
              />
              <Pressable
                style={({ pressed }) => [
                  styles.secondaryButton,
                  isActionBusy && styles.buttonDisabled,
                  pressed && !isActionBusy && styles.buttonPressed,
                ]}
                onPress={handleCustomTopUp}
                disabled={isActionBusy}
              >
                <Text style={styles.secondaryButtonText}>Add</Text>
              </Pressable>
            </View>

            {walletSuccess ? (
              <View style={styles.successBox}>
                <Text style={styles.successText}>{walletSuccess}</Text>
              </View>
            ) : null}

            {walletError ? (
              <View style={styles.errorBox}>
                <Text style={styles.errorText}>{walletError}</Text>
              </View>
            ) : null}
          </View>

          {/* Listener Selection Card */}
          <View style={styles.card}>
            <View style={styles.cardHeader}>
              <Text style={styles.cardTitle}>Available Listener</Text>
              <View style={styles.rateBadge}>
                <Text style={styles.rateBadgeText}>₹1 / started min</Text>
              </View>
            </View>

            <View style={styles.listenerRow}>
              <View style={styles.avatarCircle}>
                <Text style={styles.avatarInitial}>A</Text>
              </View>
              <View style={styles.listenerInfo}>
                <Text style={styles.listenerName}>{LISTENER_ASHA.name}</Text>
                <Text style={styles.listenerId}>ID: {LISTENER_ASHA.id}</Text>
              </View>
            </View>

            {callError ? (
              <View style={styles.errorBox}>
                <Text style={styles.errorText}>{callError}</Text>
              </View>
            ) : null}

            <Pressable
              style={({ pressed }) => [
                styles.callButton,
                isActionBusy && styles.buttonDisabled,
                pressed && !isActionBusy && styles.buttonPressed,
              ]}
              onPress={handleStartCall}
              disabled={isActionBusy}
            >
              {isStartingCall ? (
                <ActivityIndicator color="#FFFFFF" />
              ) : (
                <Text style={styles.callButtonText}>Start Call with Asha</Text>
              )}
            </Pressable>
          </View>

          {/* Transaction History Card */}
          <View style={styles.card}>
            <Text style={styles.cardTitle}>Transaction History</Text>

            {transactions.length === 0 ? (
              <Text style={styles.emptyTxText}>
                No transactions yet. Top up your wallet to get started.
              </Text>
            ) : (
              transactions.map((tx) => {
                const isCredit = tx.transaction_type === "credit";
                return (
                  <View key={String(tx.id)} style={styles.txRow}>
                    <View style={styles.txLeft}>
                      <View
                        style={[
                          styles.txTypeBadge,
                          isCredit ? styles.txCreditBadge : styles.txDebitBadge,
                        ]}
                      >
                        <Text
                          style={[
                            styles.txTypeText,
                            isCredit ? styles.txCreditText : styles.txDebitText,
                          ]}
                        >
                          {isCredit ? "CREDIT" : "DEBIT"}
                        </Text>
                      </View>
                      <Text style={styles.txDesc}>{tx.description}</Text>
                      <Text style={styles.txDate}>
                        {formatTimestamp(tx.created_at)}
                      </Text>
                    </View>
                    <Text
                      style={[
                        styles.txAmount,
                        isCredit ? styles.txCreditAmount : styles.txDebitAmount,
                      ]}
                    >
                      {isCredit ? "+" : "-"}
                      {formatRupees(tx.amount_rupees)}
                    </Text>
                  </View>
                );
              })
            )}
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: "#F8FAFC",
  },
  flex: {
    flex: 1,
  },
  scrollContent: {
    padding: 18,
    paddingBottom: 36,
    gap: 16,
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
  },
  headerTextWrap: {
    flex: 1,
  },
  heading: {
    fontSize: 28,
    fontWeight: "700",
    color: "#0F172A",
  },
  welcome: {
    fontSize: 14,
    color: "#475569",
    marginTop: 2,
  },
  logoutButton: {
    backgroundColor: "#EEF2FF",
    borderRadius: 10,
    paddingHorizontal: 14,
    paddingVertical: 9,
    borderWidth: 1,
    borderColor: "#C7D2FE",
  },
  logoutText: {
    color: "#4338CA",
    fontSize: 14,
    fontWeight: "600",
  },
  card: {
    backgroundColor: "#FFFFFF",
    borderRadius: 18,
    padding: 18,
    borderWidth: 1,
    borderColor: "#E2E8F0",
    shadowColor: "#0F172A",
    shadowOpacity: 0.04,
    shadowRadius: 10,
    shadowOffset: { width: 0, height: 3 },
    elevation: 2,
  },
  cardHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginBottom: 12,
  },
  cardTitle: {
    fontSize: 17,
    fontWeight: "700",
    color: "#0F172A",
  },
  refreshPill: {
    backgroundColor: "#F1F5F9",
    borderRadius: 999,
    paddingHorizontal: 12,
    paddingVertical: 6,
  },
  refreshText: {
    fontSize: 12,
    fontWeight: "600",
    color: "#334155",
  },
  walletLoadingRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    paddingVertical: 12,
  },
  mutedText: {
    color: "#64748B",
    fontSize: 14,
  },
  balanceBlock: {
    marginBottom: 4,
  },
  balanceAmount: {
    fontSize: 34,
    fontWeight: "700",
    color: "#0F172A",
  },
  balanceSubtext: {
    fontSize: 13,
    color: "#64748B",
    marginTop: 2,
  },
  divider: {
    height: 1,
    backgroundColor: "#E2E8F0",
    marginVertical: 14,
  },
  sectionLabel: {
    fontSize: 13,
    fontWeight: "600",
    color: "#334155",
    marginBottom: 10,
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  primaryButton: {
    backgroundColor: "#4F46E5",
    borderRadius: 12,
    paddingVertical: 13,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 10,
  },
  primaryButtonText: {
    color: "#FFFFFF",
    fontSize: 15,
    fontWeight: "600",
  },
  customTopUpRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
  },
  amountInput: {
    flex: 1,
    backgroundColor: "#F8FAFC",
    borderWidth: 1,
    borderColor: "#CBD5E1",
    borderRadius: 12,
    paddingHorizontal: 14,
    paddingVertical: 11,
    fontSize: 15,
    color: "#0F172A",
  },
  inputDisabled: {
    opacity: 0.6,
  },
  secondaryButton: {
    backgroundColor: "#EEF2FF",
    borderRadius: 12,
    paddingHorizontal: 20,
    paddingVertical: 12,
    borderWidth: 1,
    borderColor: "#C7D2FE",
  },
  secondaryButtonText: {
    color: "#4338CA",
    fontSize: 15,
    fontWeight: "600",
  },
  successBox: {
    marginTop: 12,
    backgroundColor: "#F0FDF4",
    borderRadius: 10,
    padding: 12,
    borderWidth: 1,
    borderColor: "#BBF7D0",
  },
  successText: {
    color: "#15803D",
    fontSize: 13,
    lineHeight: 18,
  },
  errorBox: {
    marginTop: 12,
    backgroundColor: "#FEF2F2",
    borderRadius: 10,
    padding: 12,
    borderWidth: 1,
    borderColor: "#FECACA",
  },
  errorText: {
    color: "#B91C1C",
    fontSize: 13,
    lineHeight: 18,
  },
  rateBadge: {
    backgroundColor: "#EEF2FF",
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  rateBadgeText: {
    color: "#4338CA",
    fontSize: 12,
    fontWeight: "600",
  },
  listenerRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    marginBottom: 14,
  },
  avatarCircle: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: "#4F46E5",
    alignItems: "center",
    justifyContent: "center",
  },
  avatarInitial: {
    color: "#FFFFFF",
    fontSize: 20,
    fontWeight: "700",
  },
  listenerInfo: {
    flex: 1,
  },
  listenerName: {
    fontSize: 18,
    fontWeight: "700",
    color: "#0F172A",
  },
  listenerId: {
    fontSize: 13,
    color: "#64748B",
    marginTop: 2,
  },
  callButton: {
    backgroundColor: "#2563EB",
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: "center",
    justifyContent: "center",
  },
  callButtonText: {
    color: "#FFFFFF",
    fontSize: 16,
    fontWeight: "600",
  },
  emptyTxText: {
    color: "#64748B",
    fontSize: 14,
    marginTop: 10,
  },
  txRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingVertical: 12,
    borderTopWidth: 1,
    borderTopColor: "#F1F5F9",
    gap: 12,
  },
  txLeft: {
    flex: 1,
  },
  txTypeBadge: {
    alignSelf: "flex-start",
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 2,
    marginBottom: 4,
  },
  txCreditBadge: {
    backgroundColor: "#DCFCE7",
  },
  txDebitBadge: {
    backgroundColor: "#EEF2FF",
  },
  txTypeText: {
    fontSize: 10,
    fontWeight: "700",
  },
  txCreditText: {
    color: "#15803D",
  },
  txDebitText: {
    color: "#4338CA",
  },
  txDesc: {
    fontSize: 14,
    fontWeight: "600",
    color: "#0F172A",
  },
  txDate: {
    fontSize: 12,
    color: "#64748B",
    marginTop: 2,
  },
  txAmount: {
    fontSize: 15,
    fontWeight: "700",
  },
  txCreditAmount: {
    color: "#15803D",
  },
  txDebitAmount: {
    color: "#0F172A",
  },
  buttonDisabled: {
    opacity: 0.6,
  },
  buttonPressed: {
    opacity: 0.85,
  },
});
