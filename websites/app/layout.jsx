import { Geist } from "next/font/google";
import "./globals.css";

const geist = Geist({ subsets: ["latin"], display: "swap" });
const title = "Open Skydive — Talk to your computer";
const description =
  "Explore the vision for an open-source, local-first macOS agent you could guide by voice or text in real time. Watch the simulated concept and read the research.";

export const metadata = {
  metadataBase: new URL("https://opendive.ai"),
  title,
  description,
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    url: "/",
    title,
    description,
    siteName: "Open Skydive",
    images: [{ url: "/freefall.webp", width: 1586, height: 992, alt: "A skydiver in orange above a sea of clouds" }],
  },
  twitter: { card: "summary_large_image", title, description, images: ["/freefall.webp"] },
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body className={geist.className}>{children}</body>
    </html>
  );
}
