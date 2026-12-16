import { Geist } from "next/font/google";
import "./globals.css";

const geist = Geist({ subsets: ["latin"], display: "swap" });
const title = "OpenDive — The open-source OpenAI Skydive alternative for macOS";
const description =
  "OpenDive is an open-source alternative to OpenAI Skydive: a macOS voice and screen agent that streams live audio and video, not screenshots.";
const image = { url: "/og.jpg", width: 1200, height: 630, alt: "A skydiver in orange above a sea of clouds" };

export const metadata = {
  metadataBase: new URL("https://opendive.ai"),
  title,
  description,
  keywords: [
    "OpenDive",
    "open source OpenAI Skydive",
    "OpenAI Skydive alternative",
    "open-source Skydive",
    "voice controlled computer use agent",
    "computer use agent for Mac",
  ],
  applicationName: "OpenDive",
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    url: "/",
    title,
    description,
    siteName: "OpenDive",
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
