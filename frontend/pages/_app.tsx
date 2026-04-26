/**
 * pages/_app.tsx — Next.js app entry with all providers.
 */
import "@/styles/globals.css";
import type { AppProps } from "next/app";
import { QueryClientProvider } from "@tanstack/react-query";
import { ReactQueryDevtools } from "@tanstack/react-query-devtools";
import { Toaster } from "react-hot-toast";
import { AuthProvider } from "@/context/AuthContext";
import { queryClient } from "@/lib/queryClient";

export default function App({ Component, pageProps }: AppProps) {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <Component {...pageProps} />

        <Toaster
          position="bottom-right"
          toastOptions={{
            style: {
              background:   "#1a2235",
              color:        "#e2e8f0",
              border:       "1px solid #2a3a54",
              borderRadius: "10px",
              fontSize:     "13px",
            },
            success: { iconTheme: { primary: "#22c55e", secondary: "#0b1120" } },
            error:   { iconTheme: { primary: "#ef4444", secondary: "#0b1120" } },
          }}
        />
      </AuthProvider>

      {/* Dev-mode query inspector */}
      {process.env.NODE_ENV === "development" && (
        <ReactQueryDevtools initialIsOpen={false} buttonPosition="bottom-left" />
      )}
    </QueryClientProvider>
  );
}
