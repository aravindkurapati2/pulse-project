import { useState } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiPost } from "../src/api/client";
import { useAuth } from "../src/context/AuthContext";

const E164_PHONE_REGEX = /^\+[1-9]\d{7,14}$/;
const SIX_DIGIT_OTP_REGEX = /^\d{6}$/;
const SEEDED_CALLER_PHONE = "+910000000001";

export default function LoginScreen() {
  const { login } = useAuth();

  const [phone, setPhone] = useState(SEEDED_CALLER_PHONE);
  const [otpCode, setOtpCode] = useState("");
  const [devOtp, setDevOtp] = useState(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [isRequestingOtp, setIsRequestingOtp] = useState(false);
  const [isVerifyingOtp, setIsVerifyingOtp] = useState(false);

  const isBusy = isRequestingOtp || isVerifyingOtp;

  async function handleRequestOtp() {
    const normalizedPhone = phone.trim();
    setErrorMessage("");
    setStatusMessage("");

    if (!E164_PHONE_REGEX.test(normalizedPhone)) {
      setErrorMessage(
        "Enter a valid phone number in E.164 format (for example, +910000000001)."
      );
      return;
    }

    setIsRequestingOtp(true);
    try {
      const data = await apiPost("/auth/otp/request", {
        phone: normalizedPhone,
      });

      setStatusMessage("OTP sent! Enter the 6-digit code below (valid for 5 minutes).");
      if (__DEV__ && typeof data?.dev_otp === "string") {
        setDevOtp(data.dev_otp);
      } else {
        setDevOtp(null);
      }
    } catch (err) {
      setDevOtp(null);
      setErrorMessage(err.message || "Could not request OTP.");
    } finally {
      setIsRequestingOtp(false);
    }
  }

  async function handleVerifyOtp() {
    const normalizedPhone = phone.trim();
    const normalizedCode = otpCode.trim();
    setErrorMessage("");

    if (!E164_PHONE_REGEX.test(normalizedPhone)) {
      setErrorMessage(
        "Enter a valid phone number in E.164 format (for example, +910000000001)."
      );
      return;
    }

    if (!SIX_DIGIT_OTP_REGEX.test(normalizedCode)) {
      setErrorMessage("Enter the 6-digit numeric OTP code.");
      return;
    }

    setIsVerifyingOtp(true);
    try {
      const data = await apiPost("/auth/otp/verify", {
        phone: normalizedPhone,
        code: normalizedCode,
      });

      if (!data?.token) {
        setErrorMessage("Server did not return an authentication token.");
        return;
      }

      await login(data.token, data.user || { phone: normalizedPhone });
    } catch (err) {
      setErrorMessage(err.message || "OTP verification failed.");
    } finally {
      setIsVerifyingOtp(false);
    }
  }

  return (
    <SafeAreaView style={styles.safeArea}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          keyboardShouldPersistTaps="handled"
        >
          <View style={styles.header}>
            <View style={styles.logoBadge}>
              <Text style={styles.logoText}>P</Text>
            </View>
            <Text style={styles.title}>Pulse</Text>
            <Text style={styles.subtitle}>
              Sign in with your phone number to continue
            </Text>
          </View>

          <View style={styles.card}>
            <Text style={styles.label}>Phone Number</Text>
            <TextInput
              style={[styles.input, isBusy && styles.inputDisabled]}
              value={phone}
              onChangeText={setPhone}
              placeholder="+910000000001"
              placeholderTextColor="#9CA3AF"
              keyboardType="phone-pad"
              autoCapitalize="none"
              autoCorrect={false}
              editable={!isBusy}
            />

            <Pressable
              style={({ pressed }) => [
                styles.secondaryButton,
                isBusy && styles.buttonDisabled,
                pressed && !isBusy && styles.buttonPressed,
              ]}
              onPress={handleRequestOtp}
              disabled={isBusy}
            >
              {isRequestingOtp ? (
                <ActivityIndicator color="#4F46E5" />
              ) : (
                <Text style={styles.secondaryButtonText}>Request OTP</Text>
              )}
            </Pressable>

            {statusMessage ? (
              <View style={styles.infoBox}>
                <Text style={styles.infoText}>{statusMessage}</Text>
              </View>
            ) : null}

            {__DEV__ && devOtp ? (
              <View style={styles.devBox}>
                <Text style={styles.devLabel}>Development Helper (Dev Mode Only)</Text>
                <Text style={styles.devCode}>OTP: {devOtp}</Text>
              </View>
            ) : null}

            <View style={styles.divider} />

            <Text style={styles.label}>6-Digit OTP</Text>
            <TextInput
              style={[styles.input, styles.otpInput, isBusy && styles.inputDisabled]}
              value={otpCode}
              onChangeText={(text) => setOtpCode(text.replace(/[^0-9]/g, ""))}
              placeholder="123456"
              placeholderTextColor="#9CA3AF"
              keyboardType="number-pad"
              maxLength={6}
              editable={!isBusy}
            />

            {errorMessage ? (
              <View style={styles.errorBox}>
                <Text style={styles.errorText}>{errorMessage}</Text>
              </View>
            ) : null}

            <Pressable
              style={({ pressed }) => [
                styles.primaryButton,
                isBusy && styles.buttonDisabled,
                pressed && !isBusy && styles.buttonPressed,
              ]}
              onPress={handleVerifyOtp}
              disabled={isBusy}
            >
              {isVerifyingOtp ? (
                <ActivityIndicator color="#FFFFFF" />
              ) : (
                <Text style={styles.primaryButtonText}>Verify & Sign In</Text>
              )}
            </Pressable>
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
    flexGrow: 1,
    justifyContent: "center",
    padding: 24,
  },
  header: {
    alignItems: "center",
    marginBottom: 28,
  },
  logoBadge: {
    width: 56,
    height: 56,
    borderRadius: 16,
    backgroundColor: "#4F46E5",
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 12,
  },
  logoText: {
    color: "#FFFFFF",
    fontSize: 26,
    fontWeight: "700",
  },
  title: {
    fontSize: 30,
    fontWeight: "700",
    color: "#0F172A",
    marginBottom: 6,
  },
  subtitle: {
    fontSize: 15,
    color: "#475569",
    textAlign: "center",
  },
  card: {
    backgroundColor: "#FFFFFF",
    borderRadius: 18,
    padding: 20,
    borderWidth: 1,
    borderColor: "#E2E8F0",
    shadowColor: "#0F172A",
    shadowOpacity: 0.05,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 4 },
    elevation: 2,
  },
  label: {
    fontSize: 14,
    fontWeight: "600",
    color: "#1E293B",
    marginBottom: 8,
  },
  input: {
    backgroundColor: "#F8FAFC",
    borderWidth: 1,
    borderColor: "#CBD5E1",
    borderRadius: 12,
    paddingHorizontal: 14,
    paddingVertical: 12,
    fontSize: 16,
    color: "#0F172A",
    marginBottom: 14,
  },
  otpInput: {
    letterSpacing: 4,
    fontWeight: "600",
  },
  inputDisabled: {
    opacity: 0.6,
  },
  primaryButton: {
    backgroundColor: "#4F46E5",
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: "center",
    justifyContent: "center",
    marginTop: 4,
  },
  primaryButtonText: {
    color: "#FFFFFF",
    fontSize: 16,
    fontWeight: "600",
  },
  secondaryButton: {
    backgroundColor: "#EEF2FF",
    borderRadius: 12,
    paddingVertical: 13,
    alignItems: "center",
    justifyContent: "center",
    borderWidth: 1,
    borderColor: "#C7D2FE",
  },
  secondaryButtonText: {
    color: "#4338CA",
    fontSize: 15,
    fontWeight: "600",
  },
  buttonDisabled: {
    opacity: 0.6,
  },
  buttonPressed: {
    opacity: 0.85,
  },
  divider: {
    height: 1,
    backgroundColor: "#E2E8F0",
    marginVertical: 18,
  },
  infoBox: {
    marginTop: 12,
    backgroundColor: "#EFF6FF",
    borderRadius: 10,
    padding: 12,
    borderWidth: 1,
    borderColor: "#BFDBFE",
  },
  infoText: {
    color: "#1D4ED8",
    fontSize: 13,
    lineHeight: 18,
  },
  devBox: {
    marginTop: 10,
    backgroundColor: "#FEFCE8",
    borderRadius: 10,
    padding: 12,
    borderWidth: 1,
    borderColor: "#FDE047",
  },
  devLabel: {
    fontSize: 12,
    fontWeight: "600",
    color: "#854D0E",
    marginBottom: 4,
  },
  devCode: {
    fontSize: 16,
    fontWeight: "700",
    color: "#713F12",
  },
  errorBox: {
    backgroundColor: "#FEF2F2",
    borderRadius: 10,
    padding: 12,
    borderWidth: 1,
    borderColor: "#FECACA",
    marginBottom: 12,
  },
  errorText: {
    color: "#B91C1C",
    fontSize: 13,
    lineHeight: 18,
  },
});
