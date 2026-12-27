"use client";

import Spinner from "./Spinner";
import { getAuthLoginUrl, isExternalAuthEnabled, savePostAuthView } from "@/lib/auth";

interface AuthModalProps {
  open: boolean;
  verifying?: boolean;
  error?: string | null;
  redirectAfterAuth?: "app" | "landing";
  onClose: () => void;
}

export default function AuthModal({
  open,
  verifying = false,
  error = null,
  redirectAfterAuth = "landing",
  onClose,
}: AuthModalProps) {
  if (!open) return null;

  const externalAuth = isExternalAuthEnabled();
  function goToExternalAuth(tab: "login" | "register") {
    savePostAuthView(redirectAfterAuth);
    window.location.href = getAuthLoginUrl(tab);
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
      onClick={onClose}
    >
      <div
        className="relative w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Close button */}
        <button
          type="button"
          onClick={onClose}
          className="absolute top-4 right-4 rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          aria-label="Close authentication modal"
        >
          <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
          </svg>
        </button>

        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white shadow-md shadow-indigo-500/25">
          <svg className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z"
            />
          </svg>
        </div>

        {verifying ? (
          <div className="py-6 text-center">
            <div className="flex items-center justify-center gap-2.5 text-sm font-medium text-slate-700 dark:text-slate-200">
              <Spinner className="h-4 w-4 text-indigo-600" />
              <span>Verifying your signed session…</span>
            </div>
          </div>
        ) : (
          <div className="text-center">
            <h2
              id="auth-modal-title"
              className="text-xl font-bold text-slate-900 dark:text-white"
            >
              Login or Register First
            </h2>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
              Please sign in or create an account before accessing the DocQ&amp;A Workspace.
            </p>

            {error && (
              <div
                role="alert"
                className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-left text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
              >
                {error}
              </div>
            )}

            {externalAuth ? (
              <div className="mt-6 grid grid-cols-2 gap-3">
                <button
                  type="button"
                  onClick={() => goToExternalAuth("login")}
                  className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
                >
                  Login
                </button>
                <button
                  type="button"
                  onClick={() => goToExternalAuth("register")}
                  className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-md shadow-indigo-500/20 transition hover:opacity-95"
                >
                  Register
                </button>
              </div>
            ) : (
              <p role="status" className="mt-6 text-sm text-slate-600 dark:text-slate-400">
                Sign-in is not configured for this deployment. The workspace administrator must deploy the PHP authentication portal, set NEXT_PUBLIC_AUTH_URL in the frontend hosting settings, and rebuild the frontend.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
