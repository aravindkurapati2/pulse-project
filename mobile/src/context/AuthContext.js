import * as SecureStore from "expo-secure-store";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Platform } from "react-native";

import { ApiError, apiGet, setAuthHooks } from "../api/client";

const TOKEN_STORAGE_KEY = "pulse_auth_token";
const USER_STORAGE_KEY = "pulse_auth_user";

const AuthContext = createContext(null);

async function _readStorage(key) {
  if (Platform.OS === "web") {
    if (typeof window === "undefined") return null;
    return window.localStorage.getItem(key);
  }
  return SecureStore.getItemAsync(key);
}

async function _writeStorage(key, value) {
  if (Platform.OS === "web") {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(key, value);
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

async function _removeStorage(key) {
  if (Platform.OS === "web") {
    if (typeof window === "undefined") return;
    window.localStorage.removeItem(key);
    return;
  }
  await SecureStore.deleteItemAsync(key);
}

export function AuthProvider({ children }) {
  const [token, setToken] = useState(null);
  const [user, setUser] = useState(null);
  const [isLoading, setIsLoading] = useState(true);

  const tokenRef = useRef(null);
  const hasRestoredRef = useRef(false);

  const clearSession = useCallback(async () => {
    tokenRef.current = null;
    setToken(null);
    setUser(null);
    try {
      await Promise.all([
        _removeStorage(TOKEN_STORAGE_KEY),
        _removeStorage(USER_STORAGE_KEY),
      ]);
    } catch {
      // Ignore storage cleanup errors so local state still clears.
    }
  }, []);

  useEffect(() => {
    setAuthHooks({
      getToken: () => tokenRef.current,
      onUnauthorized: clearSession,
    });
  }, [clearSession]);

  useEffect(() => {
    if (hasRestoredRef.current) return;
    hasRestoredRef.current = true;

    let isMounted = true;

    async function restoreSession() {
      try {
        const [savedToken, savedUserJson] = await Promise.all([
          _readStorage(TOKEN_STORAGE_KEY),
          _readStorage(USER_STORAGE_KEY),
        ]);

        if (!savedToken) {
          return;
        }

        let parsedUser = null;
        if (savedUserJson) {
          try {
            parsedUser = JSON.parse(savedUserJson);
          } catch {
            parsedUser = null;
          }
        }

        tokenRef.current = savedToken;

        try {
          const meData = await apiGet("/auth/me", {
            token: savedToken,
            auth: true,
          });
          if (!isMounted) return;
          const verifiedUser = meData?.user || parsedUser;
          setToken(savedToken);
          setUser(verifiedUser);
          if (verifiedUser) {
            await _writeStorage(USER_STORAGE_KEY, JSON.stringify(verifiedUser));
          }
        } catch (err) {
          if (!isMounted) return;
          if (err instanceof ApiError && err.status === 401) {
            await clearSession();
          } else {
            // Keep stored session when backend is temporarily unreachable.
            setToken(savedToken);
            setUser(parsedUser);
          }
        }
      } catch {
        if (isMounted) {
          await clearSession();
        }
      } finally {
        if (isMounted) {
          setIsLoading(false);
        }
      }
    }

    restoreSession();

    return () => {
      isMounted = false;
    };
  }, [clearSession]);

  const login = useCallback(async (newToken, userData = null) => {
    tokenRef.current = newToken;
    await _writeStorage(TOKEN_STORAGE_KEY, newToken);
    if (userData) {
      await _writeStorage(USER_STORAGE_KEY, JSON.stringify(userData));
    }
    setToken(newToken);
    setUser(userData);
  }, []);

  const logout = useCallback(async () => {
    await clearSession();
  }, [clearSession]);

  const value = useMemo(
    () => ({
      token,
      user,
      isAuthenticated: Boolean(token),
      isLoading,
      login,
      logout,
    }),
    [token, user, isLoading, login, logout]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside an AuthProvider.");
  }
  return ctx;
}
