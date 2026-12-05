import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Nav } from "@/components/Nav";
import { SettingsProvider } from "@/lib/settings";

export const metadata: Metadata = {
  title: "QUANT TREE INTELLIGENCE",
  description: "Quantitative market research & simulated paper trading platform. No real-money execution.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#060b16",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-theme="dark" suppressHydrationWarning>
      <body className="min-h-screen">
        <SettingsProvider>
          <Nav />
          <main className="mx-auto w-full max-w-[1800px] px-2 py-3 sm:px-4">{children}</main>
          <footer className="border-t border-line px-4 py-3 text-center text-[10px] text-muted">
            QUANT TREE INTELLIGENCE is research software. Probabilities are model estimates, not forecasts or advice.
            Paper trading is simulated; this application never places real orders, connects wallets or requests keys.
          </footer>
        </SettingsProvider>
      </body>
    </html>
  );
}
