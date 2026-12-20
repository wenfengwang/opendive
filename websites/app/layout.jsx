import { Geist } from "next/font/google";
import "./globals.css";

const geist = Geist({ subsets: ["latin"], display: "swap" });
const title = "OpenDive — Open-source framework for full-duplex computer use";
const description =
  "OpenDive is an open-source framework for native full-duplex computer use, from data collection and training to real-time inference and end-to-end evaluation.";
const image = { url: "/og.jpg", width: 1200, height: 630, alt: "A skydiver in orange above a sea of clouds" };

export const metadata = {
  metadataBase: new URL("https://opendive.ai"),
  title,
  description,
  keywords: [
    "OpenDive",
    "native full-duplex models",
    "computer use",
    "open-source framework",
    "data collection",
    "model training",
    "real-time inference",
    "end-to-end evaluation",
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
