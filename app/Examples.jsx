"use client";

import { useState } from "react";

const examples = [
  ["Writing", "Turn my notes into an email. Let me read it before you send it."],
  ["Design", "Move the photo to the left. A little more. Right there."],
  ["Planning", "Find a free hour on Friday and block it off for writing."],
];

function Waveform({ seed }) {
  return (
    <svg className="waveform" aria-hidden="true" viewBox="0 0 480 110">
      {Array.from({ length: 80 }, (_, index) => {
        const phase = index * 0.14 + seed;
        const amplitude = Math.sin((Math.PI * index) / 79) ** 1.4;
        const height = 4 + 92 * amplitude * Math.abs(Math.sin(phase) * Math.cos(phase * 4.4));
        return <rect key={index} x={index * 6 + 1} y={(110 - height) / 2} width="3.6" height={height} rx="1.8" />;
      })}
    </svg>
  );
}

export default function Examples() {
  const [current, setCurrent] = useState(0);
  function change(delta) {
    setCurrent((value) => (value + delta + examples.length) % examples.length);
  }

  return (
    <div className="examples" role="group" aria-label="Sample voice requests">
      <Waveform seed={current} />
      <div aria-live="polite" aria-atomic="true">
        <p key={current}>“{examples[current][1]}”</p>
      </div>
      <div className="stepper">
        <button type="button" aria-label="Previous example" onClick={() => change(-1)}>←</button>
        <span>{examples[current][0]}</span>
        <button type="button" aria-label="Next example" onClick={() => change(1)}>→</button>
      </div>
    </div>
  );
}
