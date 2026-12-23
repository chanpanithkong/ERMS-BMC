import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";
import { AuthProvider } from "@/components/auth-provider";
import { AppShell } from "@/components/app-shell";

const geistSans = localFont({
  src: [{ path: "./fonts/geist-latin.woff2", weight: "100 900" }, { path: "./fonts/geist-latin-ext.woff2", weight: "100 900" }],
  variable: "--font-geist-sans",
  display: "swap",
  fallback: ["ui-sans-serif", "system-ui", "sans-serif"],
});

const geistMono = localFont({
  src: [{ path: "./fonts/geist-mono-latin.woff2", weight: "100 900" }],
  variable: "--font-geist-mono",
  display: "swap",
  fallback: ["ui-monospace", "monospace"],
});

const khmer = localFont({
  src: [{ path: "./fonts/kantumruy-pro-khmer.woff2", weight: "100 700" }],
  variable: "--font-khmer",
  display: "swap",
  fallback: ["Kantumruy Pro", "sans-serif"],
  declarations: [
    { prop: "unicode-range", value: "U+1780-17FF, U+19E0-19FF, U+200B-200D, U+25CC" },
  ],
});

export const metadata: Metadata = {
  title: { default: "ERMS — Rental Management System", template: "%s · ERMS" },
  description: "Rental Management System (ERMS) - implementation of RMS-RENT-SRS-001",
};

const themeScript = `try{var t=localStorage.getItem("app.theme");if(t)document.documentElement.dataset.theme=t;var a=localStorage.getItem("app.accent");if(a)document.documentElement.dataset.accent=a;var x=localStorage.getItem("app.text");if(x&&x!=="md")document.documentElement.dataset.text=x}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} ${khmer.variable} antialiased`}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="font-sans">
        <AuthProvider>
          <AppShell>{children}</AppShell>
        </AuthProvider>
      </body>
    </html>
  );
}
