import Image from "next/image";
import Concept from "./Concept";
import Examples from "./Examples";

const repository = "https://github.com/wenfengwang/opendive";
const download = repository + "/releases/latest/download/OpenDive.dmg";

const research = [
  ["skydive", "Architecture", "Skydive can act while you speak and keep watching as the screen changes.", "M3 7l9-5 9 5-9 5-9-5Zm0 5 9 5 9-5M3 17l9 5 9-5"],
  ["performance", "Speed and latency", "Skydive reacted to visual targets 17× or 26× faster. Full tasks on OSWorld were over 5× faster.", "M3 18a10 10 0 1 1 18 0M12 14l5-6M3 18h18"],
  ["safety", "Safety and privacy", "Taking over the mouse can pause a task. Stop ends it.", "M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5l-8-3Zm-3.5 10 2.5 2.5 4.5-5"],
];

const contribute = "Tell us about a task you’d like to guide by voice. Where would you want the assistant to pause or let you take over?";

const questions = [
  ["What is Open Skydive?", "Open Skydive is an independent, open-source alternative to OpenAI Skydive. Our goal is a desktop agent for macOS that you can guide by voice or text in real time. It’s in early development."],
  ["Can I try Open Skydive today?", <>Yes. <a href={download}>Download the macOS app</a> (macOS 14 or later). It’s an early release and updates itself. You can also watch the simulated concept and read three research notes. The chart and sample requests are illustrative ideas, not committed features.</>, "Yes. Download the macOS app (macOS 14 or later). It’s an early release and updates itself. You can also watch the simulated concept and read three research notes. The chart and sample requests are illustrative ideas, not committed features."],
  ["Is Open Skydive free and open source?", "Yes. Open Skydive’s original work is released under the MIT License and developed in the open on GitHub."],
  ["Is Open Skydive affiliated with OpenAI?", "No. Open Skydive is an independent project inspired by OpenAI’s Skydive. It is not affiliated with or endorsed by OpenAI."],
  ["Which platforms will Open Skydive support?", "Open Skydive is being built for macOS first. Other platforms may follow later."],
  ["Does this site use my microphone or screen?", "No. The animation and examples use sample data. They run in your browser without recording audio, reading your screen or controlling any apps."],
  ["How can I contribute?", <>{contribute} <a href={repository + "/issues"}>Share an example on GitHub</a>.</>, contribute + " Share an example on GitHub."],
];

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "WebSite",
      "@id": "https://opendive.ai/#website",
      url: "https://opendive.ai/",
      name: "Open Skydive",
      inLanguage: "en",
      publisher: { "@id": "https://opendive.ai/#organization" },
    },
    {
      "@type": "Organization",
      "@id": "https://opendive.ai/#organization",
      name: "Open Skydive",
      url: "https://opendive.ai/",
      sameAs: [repository],
    },
    {
      "@type": "SoftwareSourceCode",
      name: "Open Skydive",
      alternateName: "Open-source OpenAI Skydive alternative",
      description: "An independent, open-source alternative to OpenAI Skydive: an early-stage macOS agent you guide by voice or text in real time. Not affiliated with OpenAI.",
      url: "https://opendive.ai/",
      codeRepository: repository,
      license: "https://opensource.org/licenses/MIT",
      creativeWorkStatus: "In development",
      keywords: "open source OpenAI Skydive, OpenAI Skydive alternative, voice controlled computer use agent, macOS",
      author: { "@id": "https://opendive.ai/#organization" },
    },
    {
      "@type": "FAQPage",
      mainEntity: questions.map(([question, answer, text = answer]) => ({
        "@type": "Question",
        name: question,
        acceptedAnswer: { "@type": "Answer", text },
      })),
    },
  ],
};

function Logo() {
  return (
    <a className="logo" href="#top">
      <svg width="40" height="32" aria-hidden="true" viewBox="0 0 42 28" fill="currentColor">
        <path d="M0 5 15 9 21 16 27 9 42 5 21 27Z" />
        <path d="M6 1 17 4 21 9 25 4 36 1 26 7 21 13 16 7Z" />
      </svg>
      Open Skydive
    </a>
  );
}

function Arrow({ direction = "diagonal" }) {
  return (
    <svg aria-hidden="true" className={"arrow " + direction} width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M5 12h14m-7-7 7 7-7 7" />
    </svg>
  );
}

function Github() {
  return (
    <a href={repository} className="github">
      <svg width="19" height="19" viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
        <path d="M12 .5a11.8 11.8 0 0 0-3.73 23c.6.11.81-.26.81-.57v-2.22c-3.31.72-4-1.4-4-1.4-.54-1.39-1.33-1.76-1.33-1.76-1.09-.75.08-.73.08-.73 1.21.08 1.84 1.23 1.84 1.23 1.07 1.83 2.8 1.3 3.48.99.11-.77.42-1.3.76-1.6-2.64-.3-5.42-1.32-5.42-5.9 0-1.3.47-2.36 1.23-3.19-.13-.3-.54-1.51.12-3.15 0 0 1-.32 3.27 1.22a11.5 11.5 0 0 1 5.96 0c2.27-1.54 3.26-1.22 3.26-1.22.66 1.64.25 2.85.12 3.15.77.83 1.23 1.9 1.23 3.19 0 4.59-2.79 5.59-5.44 5.89.43.37.81 1.1.81 2.22v3.28c0 .32.22.69.82.57A11.8 11.8 0 0 0 12 .5Z"/>
      </svg>
      GitHub <Arrow />
    </a>
  );
}

function Hero() {
  return (
    <section className="hero" id="top" aria-labelledby="title">
      <div className="sky">
        <Image src="/freefall.webp" alt="" fill preload />
      </div>
      <header>
        <Logo />
        <nav aria-label="Main navigation">
          <a href="#vision">Vision</a>
          <a href="#research">Research</a>
          <a href="#faq">FAQ</a>
        </nav>
        <Github />
      </header>
      <div className="heroCopy">
        <span className="status">In development</span>
        <h1 id="title"><span className="kicker">Open Skydive: the open-source OpenAI Skydive alternative</span>Talk to your<br />computer.</h1>
        <p>Our goal is an open-source desktop agent for macOS that you can guide by voice or text in real time.</p>
        <div className="heroActions">
          <Concept />
          <a className="read" href={download}>Download for macOS <Arrow direction="down" /></a>
        </div>
      </div>
      <a className="scroll" href="#vision"><span><Arrow direction="down" /></span>Scroll to explore</a>
    </section>
  );
}

export default function Page() {
  return (
    <main>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(structuredData).replace(/</g, "\\u003c") }} />
      <Hero />
      <section id="vision" className="article sectionGrid">
        <div>
          <h2>Work out loud.</h2>
          <p>Imagine asking for two paragraphs in Apple Notes. As the first line appears, you change your mind. “Actually, make it one sentence in Chinese.”</p>
          <p>We want to explore whether the agent can revise the same draft as you speak, then hand it back when you start typing.</p>
        </div>
        <Examples />
      </section>
      <section id="research" className="paper">
        <div className="article sectionGrid">
          <div>
            <h2>Open research</h2>
            <p>These findings describe OpenAI’s Skydive. For Open Skydive, we want to know how quickly a correction can change the very next action.</p>
          </div>
          <div>
            {research.map(([slug, title, description, icon]) => (
              <a className="note" key={slug} href={repository + "/blob/main/docs/research/" + slug + ".md"}>
                <svg aria-hidden="true" width="25" height="25" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.6">
                  <path d={icon} />
                </svg>
                <div><h3>{title}</h3><span>{description}</span></div>
                <Arrow />
              </a>
            ))}
          </div>
        </div>
      </section>
      <section id="faq" className="article sectionGrid">
        <h2>FAQ</h2>
        <div>{questions.map(([question, answer]) => (
          <details key={question}>
            <summary>{question}</summary>
            <p>{answer}</p>
          </details>
        ))}</div>
      </section>
      <footer>
        <Logo />
        <span>An independent open-source project, not affiliated with OpenAI.</span>
        <Github />
      </footer>
    </main>
  );
}
