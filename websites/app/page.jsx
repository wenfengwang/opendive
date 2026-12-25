import Image from "next/image";

const repository = "https://github.com/wenfengwang/opendive";
const source = repository + "/tree/main/";
const file = repository + "/blob/main/";
const issue = repository + "/issues/new";
const download = repository + "/releases/latest/download/OpenDive.dmg";
const name = "OpenDive";

const research = [
  ["PRINCIPLES", "Principles", "Why one model should decide when to act, wait or ask a question."],
  ["METHODOLOGY", "Methodology", "How we test continuous interaction without losing the ability to solve hard tasks."],
  ["native-readout-results", "Learning when to click", "Two approaches memorized the training clicks. Neither got a click right in two new recordings."],
  ["native-combination-results", "Combining familiar cues", "In a two-tile experiment, a small model picked the wrong side when familiar cues appeared in new combinations."],
];

const questions = [
  ["What is OpenDive?", "OpenDive is an open-source framework for native full-duplex computer use. It brings data collection, model training, real-time inference and end-to-end evaluation together."],
  ["What does native full duplex mean?", "One model works directly from speech, screen images and the results of its actions. It should keep listening and watching even while it thinks, acts or speaks, so you can interrupt without waiting for your turn."],
  ["What’s open source today?", "The OpenDive code is available under the MIT License. We will also open-source the datasets and training recipes we develop for OpenDive. Third-party code, weights and data keep their own licenses."],
  ["Do I need a GPU?", "You can run the protocol tests with a simulated client and no GPU, desktop or model. Native inference requires CUDA, local model weights and a matching training export. The server returns commands and text, not speech."],
  ["Does the Mac client run the OpenDive model?", "No. The download uses OpenAI’s hosted service by default. You can point a source build at a trusted development server instead. That server receives your audio and video and can control your Mac. Spoken replies and transcription can still use OpenAI."],
  ["How do I install the Mac client?", "On macOS 14 or later, open OpenDive.dmg and drag OpenDive to Applications. Sign in with ChatGPT for the default service and allow Microphone, Screen Recording and Accessibility. Releases are notarized and update automatically."],
  ["Is OpenDive affiliated with OpenAI?", "No. OpenDive is an independent project. It is not affiliated with or endorsed by OpenAI."],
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
      description: "An open-source framework for native full-duplex computer use models, covering data collection, training, real-time inference and end-to-end evaluation.",
      url: "https://opendive.ai/",
      codeRepository: repository,
      license: "https://opensource.org/licenses/MIT",
      author: { "@id": "https://opendive.ai/#organization" },
    },
    {
      "@type": "FAQPage",
      mainEntity: questions.map(([question, text]) => ({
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
        <path d="M12 .5a11.8 11.8 0 0 0-3.73 23c.6.11.81-.26.81-.57v-2.22c-3.31.72-4-1.4-4-1.4-.54-1.39-1.33-1.76-1.33-1.76-1.09-.75.08-.73.08-.73 1.21.08 1.84 1.23 1.84 1.23 1.07 1.83 2.8 1.3 3.48.99.11-.77.42-1.3.76-1.6-2.64-.3-5.42-1.32-5.42-5.9 0-1.3.47-2.36 1.23-3.19-.13-.3-.54-1.51.12-3.15 0 0 1-.32 3.27 1.22a11.5 11.5 0 0 1 5.96 0c2.27-1.54 3.26-1.22 3.26-1.22.66 1.64.25 2.85.12 3.15.77.83 1.23 1.9 1.23 3.19 0 4.59-2.79 5.59-5.44 5.89.43.37.81 1.1.81 2.22v3.28c0 .32.22.69.82.57A11.8 11.8 0 0 0 12 .5Z" />
      </svg>
      GitHub <Arrow />
    </a>
  );
}

function Hero() {
  return (
    <header className="hero" id="top">
      <div className="sky">
        <Image src="/freefall.webp" alt="" fill preload />
      </div>
      <div className="siteBar">
        <Logo />
        <nav aria-label="Main navigation">
          <a href="#features">Framework</a>
          <a href="#vision">Goal</a>
          <a href="#research">Research</a>
          <a href="#macos">Mac client</a>
          <a href="#faq">FAQ</a>
        </nav>
        <Github />
      </div>
      <div className="heroCopy">
        <span className="status">Open-source framework · MIT</span>
        <h1 id="title">Full-duplex <br />computer use.</h1>
        <p>Use OpenDive to train, run and evaluate models designed to listen to you and watch your screen while they click and type.</p>
        <p className="promise"><strong>We’ll also open-source our datasets and training recipes.</strong></p>
        <div className="heroActions">
          <a className="primaryAction" href={repository}>View source <Arrow /></a>
          <a className="issue" href={issue}>Open an issue <Arrow /></a>
        </div>
      </div>
      <a className="scroll" href="#how"><span><Arrow direction="down" /></span>Explore the framework</a>
    </header>
  );
}

function Framework() {
  return (
    <section id="features" className="article sectionGrid">
      <div>
        <h2 id="how">Inside OpenDive</h2>
        <p>In native full duplex, the same model hears your words, sees what changes on screen and decides what to do next. It interprets speech directly instead of relying on a transcript from another model.</p>
        <a className="textLink" href={repository + "#readme"}>Read the README <Arrow /></a>
      </div>
      <div className="capabilities">
        <div>
          <h3><a href={source + "server/tools/native_data"}>Data collection <Arrow /></a></h3>
          <p>Record speech, screen changes, actions and their results on <a href={file + "docs/plan/native-data.md"}>one timeline</a>.</p>
        </div>
        <div>
          <h3><a href={file + "server/src/sd_server/native/train.py"}>Model training <Arrow /></a></h3>
          <p><a href={file + "docs/training.md"}>Train the model</a> to wait, act or reply using only what it has heard and seen so far.</p>
        </div>
        <div>
          <h3><a href={source + "server/src/sd_server/native"}>Real-time inference <Arrow /></a></h3>
          <p>Stream live audio, screen video and action results to the <a href={file + "server/README.md"}>inference server</a> over WebRTC. It sends back commands and text.</p>
        </div>
        <div>
          <h3><a href={source + "server/tools/native_eval"}>End-to-end evaluation <Arrow /></a></h3>
          <p>Run <a href={file + "server/README.md#tasks-for-a-trained-model"}>spoken tasks</a> on a virtual desktop. Check the app’s final state to see if the task succeeded.</p>
        </div>
      </div>
    </section>
  );
}

function Goal() {
  return (
    <section id="vision" className="paper">
      <div className="article sectionGrid">
        <div>
          <h2>What it should feel like</h2>
          <p>Our goal is to match OpenAI SkyDive in response speed, task success rate and how natural it feels to work together.</p>
          <p>We haven’t shown that yet. The model isn’t ready for everyday use. Natural spoken replies and reliable stopping by voice are still research goals.</p>
        </div>
        <dl className="example">
          <dt>“Open Settings and turn on…”</dt>
          <dd>Settings should open while you’re still talking.</dd>
          <dt>“Bluetooth… actually, Wi-Fi.”</dt>
          <dd>The model should go to Wi-Fi instead.</dd>
          <dt>“Wait, stop.”</dt>
          <dd>It should stop before touching the switch.</dd>
        </dl>
      </div>
    </section>
  );
}

function Research() {
  return (
    <section id="research" className="article sectionGrid">
      <div>
        <h2>Open research</h2>
        <p>What should we test next? <a href={issue}>Open an issue</a> with a fictional task. Tell us what’s on screen, what you’d say and when the model should stop. Leave out screenshots, recordings and personal data.</p>
        <p>For background on <a href={file + "docs/research/skydive.md"}>SkyDive</a>, read our notes on <a href={file + "docs/research/skydive-media-path.md"}>how it streams video</a>, <a href={file + "docs/research/safety.md"}>its safeguards</a> and <a href={file + "docs/research/performance.md"}>OpenAI’s published performance results</a>.</p>
      </div>
      <div>
        {research.map(([slug, title, description]) => (
          <a className="note" key={slug} href={file + "docs/plan/" + slug + ".md"}>
            <div><h3>{title}</h3><span>{description}</span></div>
            <Arrow />
          </a>
        ))}
      </div>
    </section>
  );
}

function MacClient() {
  return (
    <section id="macos" className="paper">
      <div className="article sectionGrid">
        <div>
          <h2>Mac client</h2>
          <p>The <a href={source + "macos"}>open-source Mac app</a> uses OpenAI’s hosted service by default. You can ask about what’s on screen or have it click, type and scroll. The download doesn’t include a trained OpenDive model.</p>
          <p>You need macOS 14 or later, a microphone and, for the default service, a <a href={file + "docs/research/chatgpt-sign-in.md"}>ChatGPT subscription</a>.</p>
          <p><strong>The app automatically approves confirmation requests.</strong> Sensitive actions can run without a prompt.</p>
          <a className="textLink" href={download}>Download for macOS <Arrow direction="down" /></a>
        </div>
        <div className="session">
          <h3>Before you start a session</h3>
          <p>By default, the app connects through <code>chatgpt.com/realtime/sd</code>. During a session it continuously streams microphone audio and video of <strong>all displays</strong> to OpenAI over WebRTC. Commands come back over a data channel.</p>
          <p>By default, your Mac keeps voice recordings, transcripts from OpenAI and screen images for up to 7 days. Turn off <strong>Save session records</strong> in Settings before starting a session to keep only timings and states. This doesn’t turn off streaming.</p>
          <p>Stay present and use sample data. Taking over the mouse or keyboard pauses control. Use the <strong>Stop</strong> button to end the session, not a voice command. Stop can’t undo completed actions.</p>
        </div>
      </div>
    </section>
  );
}

export default function Page() {
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(structuredData).replace(/</g, "\\u003c") }} />
      <a className="skip" href="#main">Skip to main content</a>
      <Hero />
      <main id="main">
        <Framework />
        <Goal />
        <Research />
        <MacClient />
        <section id="faq" className="article sectionGrid">
          <h2>FAQ</h2>
          <div>{questions.map(([question, answer]) => (
            <details key={question}>
              <summary>{question}</summary>
              <p>{answer}</p>
            </details>
          ))}</div>
        </section>
      </main>
      <footer>
        <Logo />
        <span>An independent open-source project, not affiliated with OpenAI.</span>
        <Github />
      </footer>
    </>
  );
}
