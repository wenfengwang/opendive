import Image from "next/image";

const repository = "https://github.com/wenfengwang/opendive";
const download = repository + "/releases/latest/download/OpenDive.dmg";
const name = "OpenDive";

const features = [
  ["Live WebRTC audio and video", "✅", "✅"],
  ["Voice input", "✅", "✅"],
  ["Typing input", "✅", "❌"],
  ["Spoken replies", "❌", "✅"],
  ["Multiple displays", "✅", "✅"],
  ["Mouse and keyboard control", "✅", "✅"],
  ["Labels and shapes on screen", "✅", "✅"],
  ["Freehand ink and canvas windows", "✅", "❌"],
  ["Pauses when you take over", "✅", "✅"],
  ["Stop button", "✅", "✅"],
  ["Esc twice to stop", "✅", "❌"],
  ["Global shortcut", "✅", "❌"],
  ["Custom instructions", "✅", "❌"],
  ["Action and model speed", "✅", "❌"],
  ["Safety review and click confirmation", "✅", "🚧"],
  ["Session history and recordings", "❌", "✅"],
  ["Automatic reconnect", "✅", "✅"],
  ["macOS 14 to 25", "❌", "✅"],
  ["Open source", "❌", "✅"],
];

const diagram = `microphone + screen video ──WebRTC──▶ chatgpt.com/realtime/sd
                                           │
          spoken replies ◀─────────────────┤
                                           ▼
your Mac ◀── input executor ◀── action gate ◀── computer.* commands
     └────── on-screen drawings ◀──────────────── (label, line, shape)`;

const research = [
  ["skydive", "How Skydive works", "Skydive can act while you speak and keep watching as the screen changes.", "M3 7l9-5 9 5-9 5-9-5Zm0 5 9 5 9-5M3 17l9 5 9-5"],
  ["skydive-media-path", "The media path", "Desktop video travels over WebRTC and reaches the model as timestamped pictures.", "M3 18a10 10 0 1 1 18 0M12 14l5-6M3 18h18"],
  ["safety", "Safety and privacy", "Taking over the mouse can pause a task. Stop ends it.", "M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5l-8-3Zm-3.5 10 2.5 2.5 4.5-5"],
  ["chatgpt-sign-in", "Signing in with ChatGPT", "How OpenDive connects to your ChatGPT account and where the tokens are kept.", "M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4M10 17l5-5-5-5M15 12H3"],
];

const contribute = "Tell us about a task you’d like to hand to a voice agent, and where it should stop and let you take over.";

const questions = [
  ["What is OpenDive?", "OpenDive is an independent, open-source voice and screen agent for macOS, in the spirit of OpenAI Skydive. Talk to it about what is on your screen. It answers aloud, clicks, types, scrolls and draws on the screen to show you things."],
  ["Is it a screenshot agent?", "No. Your microphone and a live video of your displays stream to the model over WebRTC, so it sees and hears continuously, including while it acts. It does not take a screenshot before each step."],
  ["Why only ChatGPT sign-in?", "The real-time audio and video channel OpenDive uses is only open to ChatGPT accounts. There is no public API for it, so API keys and other models are not supported for now."],
  ["How do I install it?", <>Download <a href={download}>OpenDive.dmg</a>, drag it to Applications, sign in with ChatGPT and allow Screen Recording, Accessibility and the Microphone. It needs macOS 14 or later. Releases are notarized and update themselves.</>, "Download OpenDive.dmg, drag it to Applications, sign in with ChatGPT and allow Screen Recording, Accessibility and the Microphone. It needs macOS 14 or later. Releases are notarized and update themselves."],
  ["What does it send to OpenAI?", "While a session runs, microphone audio and video of your displays stream to OpenAI, including anything visible on screen. Session records stay on your Mac for 7 days, and you can turn them off in Settings."],
  ["Is it safe to let it control my Mac?", "Try it with sample data and stay present. Confirmation requests from the model are currently approved automatically, so there is no prompt before a sensitive action. Moving the mouse or typing stops it at once, and Stop ends capture and control, but it cannot undo completed actions."],
  ["Is it free and open source?", "Yes. OpenDive is released under the MIT License and developed in the open on GitHub."],
  ["Is it affiliated with OpenAI?", "No. OpenDive is an independent project inspired by OpenAI’s Skydive. It is not affiliated with or endorsed by OpenAI."],
  ["How can I contribute?", <>{contribute} <a href={repository + "/issues"}>Share an example on GitHub</a>.</>, contribute + " Share an example on GitHub."],
];

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "WebSite",
      "@id": "https://opendive.ai/#website",
      url: "https://opendive.ai/",
      name,
      inLanguage: "en",
      publisher: { "@id": "https://opendive.ai/#organization" },
    },
    {
      "@type": "Organization",
      "@id": "https://opendive.ai/#organization",
      name,
      url: "https://opendive.ai/",
      sameAs: [repository],
    },
    {
      "@type": "SoftwareSourceCode",
      name,
      alternateName: "Open-source OpenAI Skydive alternative",
      description: "An independent, open-source alternative to OpenAI Skydive: a macOS voice and screen agent that streams live audio and video over WebRTC, not screenshots. Not affiliated with OpenAI.",
      url: "https://opendive.ai/",
      codeRepository: repository,
      license: "https://opensource.org/licenses/MIT",
      keywords: "open source OpenAI Skydive, OpenAI Skydive alternative, voice controlled computer use agent, WebRTC, macOS",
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
      OpenDive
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
          <a href="#features">Features</a>
          <a href="#how">How it works</a>
          <a href="#research">Research</a>
          <a href="#faq">FAQ</a>
        </nav>
        <Github />
      </header>
      <div className="heroCopy">
        <span className="status">Open source · MIT</span>
        <h1 id="title"><span className="kicker">OpenDive: the open-source OpenAI Skydive alternative</span>Talk to your<br />computer.</h1>
        <p>A voice and screen agent for macOS. It streams live audio and video, not screenshots, so it sees and hears while it acts.</p>
        <div className="heroActions">
          <a className="primaryAction" href={download}>Download for macOS <Arrow direction="down" /></a>
          <a className="read" href={repository + "#readme"}>Read the README <Arrow /></a>
        </div>
      </div>
      <a className="scroll" href="#features"><span><Arrow direction="down" /></span>Scroll to explore</a>
    </section>
  );
}

export default function Page() {
  return (
    <main>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(structuredData).replace(/</g, "\\u003c") }} />
      <Hero />
      <section id="features" className="article sectionGrid">
        <div>
          <h2>Real time, not screenshots.</h2>
          <p>OpenDive streams your microphone and a live video of your displays to the model over WebRTC. It keeps watching while it clicks and types.</p>
          <p>That channel is only open to ChatGPT accounts, so for now OpenDive supports ChatGPT subscription login only.</p>
        </div>
        <div className="tableWrap">
          <table>
            <thead><tr><th scope="col">Feature</th><th scope="col">OpenAI Skydive</th><th scope="col">OpenDive</th></tr></thead>
            <tbody>{features.map(([feature, skydive, opendive]) => (
              <tr key={feature}><th scope="row">{feature}</th><td>{skydive}</td><td>{opendive}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </section>
      <section id="how" className="article sectionGrid">
        <div>
          <h2>How it works</h2>
          <p>Audio (Opus) and screen video (H.264) are two continuous WebRTC tracks. The model streams <code>computer.*</code> commands back on a data channel.</p>
          <p>Each command passes a local action gate before it becomes mouse or keyboard input, and gets a result back. Commands based on an outdated picture are skipped, not replayed.</p>
        </div>
        <pre className="diagram" aria-label="Data flow between your Mac and the realtime endpoint">{diagram}</pre>
      </section>
      <section id="research" className="paper">
        <div className="article sectionGrid">
          <div>
            <h2>Open research</h2>
            <p>Notes on how OpenAI’s Skydive works, and how OpenDive signs in and connects.</p>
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
