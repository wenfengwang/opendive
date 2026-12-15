import { Geist } from "next/font/google";
import "./globals.css";

const geist = Geist({ subsets: ["latin"], display: "swap" });
const title = "Open Skydive — The open-source OpenAI Skydive alternative for macOS";
const description =
  "Open Skydive is an independent, open-source (MIT) alternative to OpenAI Skydive: an early-stage, local-first macOS agent you guide by voice or text.";
const image = { url: "/og.jpg", width: 1200, height: 630, alt: "A skydiver in orange above a sea of clouds" };

export const metadata = {
  metadataBase: new URL("https://opendive.ai"),
  title,
  description,
  keywords: [
    "Open Skydive",
    "open source OpenAI Skydive",
    "OpenAI Skydive alternative",
    "open-source Skydive",
    "voice controlled computer use agent",
    "computer use agent for Mac",
    "local-first macOS agent",
  ],
  applicationName: "Open Skydive",
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    url: "/",
    title,
    description,
    siteName: "Open Skydive",
    locale: "en_US",
    images: [image],
  },
  twitter: { card: "summary_large_image", title, description, images: [image] },
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body className={geist.className}>{children}</body>
    </html>
  );
}
