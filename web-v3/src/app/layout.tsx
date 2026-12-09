import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

// Self-hosted fonts: no request to a third-party font service from clinic or patient browsers.
const dmSans = localFont({
  src: "./fonts/dm-sans.woff2",
  variable: "--font-dm-sans",
  weight: "100 1000",
  display: "swap",
});

const instrumentSerif = localFont({
  src: "./fonts/instrument-serif.ttf",
  variable: "--font-instrument-serif",
  weight: "400",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Herald Health — Clinical Command",
  description:
    "Remote patient monitoring, 21-day personal baseline telemetry, scheduled visit prep, and prescribed wearable care.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${dmSans.variable} ${instrumentSerif.variable}`}
    >
      <body className="min-h-screen font-sans">{children}</body>
    </html>
  );
}
