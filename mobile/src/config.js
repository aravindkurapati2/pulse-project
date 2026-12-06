import { Platform } from "react-native";

const DEFAULT_API_BASE_URL =
  Platform.OS === "android"
    ? "http://10.0.2.2:5000"
    : "http://127.0.0.1:5000";

const configuredUrl = process.env.EXPO_PUBLIC_API_BASE_URL?.trim();

export const API_BASE_URL = (configuredUrl || DEFAULT_API_BASE_URL).replace(
  /\/+$/,
  ""
);
