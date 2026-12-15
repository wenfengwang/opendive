"use client";

import { useEffect, useId, useRef, useState } from "react";
import styles from "./Concept.module.css";

const sales = [
  ["Jan", 36],
  ["Feb", 52],
  ["Mar", 45],
  ["Apr", 69],
  ["May", 91],
  ["Jun", 78],
];

const steps = [
  ["Select", "Turn these sales into a bar chart."],
  ["Chart", "Here’s the first half of the year."],
  ["Highlight", "Highlight the best month in orange."],
];

const duration = 150; // tenths of a second

function PlaybackIcon({ playing, ended }) {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
      {ended ? (
        <path d="M4 10a8 8 0 1 1 1 6M4 4v6h6" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" />
      ) : playing ? (
        <path d="M5 4h5v16H5zm9 0h5v16h-5z" />
      ) : (
        <path d="M6 4.8a1.3 1.3 0 0 1 2-1.1l12 7.2a1.3 1.3 0 0 1 0 2.2L8 20.3a1.3 1.3 0 0 1-2-1.1z" />
      )}
    </svg>
  );
}

function Desktop({ time, step, playing }) {
  const highlighted = time >= 123;
  const phase = time < 15 ? "waiting" : time < 50 ? "selected" : highlighted ? "highlighted" : "chart";
  return (
    <div className={styles.scene} data-phase={phase} data-playing={playing}>
      <div className={styles.sheet} aria-hidden="true">
        <div className={styles.titlebar}>
          <i />
          First half sales
        </div>
        <div className={styles.grid}>
          <div className={styles.table}>
            <div><span>Month</span><span>Sales</span></div>
            {sales.map(([month, value]) => (
              <div key={month}><span>{month}</span><span>${value}k</span></div>
            ))}
          </div>
          <div className={styles.plot}>
            <strong>Monthly sales</strong>
            <div className={styles.bars}>
              {sales.map(([month, value]) => (
                <div key={month} style={{height: value + "%"}}>
                  <span>{month}</span>
                </div>
              ))}
            </div>
          </div>
          <svg className={styles.cursor} viewBox="0 0 24 28">
            <path d="M2 2l20 14-9 1-5 9z" fill="#075bcc" stroke="white" strokeWidth="2" strokeLinejoin="round" />
          </svg>
        </div>
      </div>
      <div className={styles.prompt} aria-live="polite">
        {step !== 1 && !highlighted && (
          <span className={styles.wave} aria-hidden="true">
            {[35, 60, 100, 65, 85, 45, 25].map((size, i) => (
              <i key={i} style={{height: size + "%", animationDelay: -i * 0.12 + "s"}} />
            ))}
          </span>
        )}
        {highlighted ? "May led with $91k in sales." : steps[step][1]}
      </div>
    </div>
  );
}

export default function Concept() {
  const dialog = useRef(null);
  const title = useId();
  const [time, setTime] = useState(0);
  const [running, setRunning] = useState(false);
  const ended = time === duration;
  const playing = running && !ended;
  const step = Math.min(2, Math.floor(time / 50));

  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => setTime(t => Math.min(t + 1, duration)), 100);
    return () => clearInterval(timer);
  }, [playing]);

  function open() {
    setTime(0);
    setRunning(!window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    dialog.current.showModal();
  }

  return (
    <>
      <button className="primaryAction" type="button" onClick={open} aria-haspopup="dialog">
        <PlaybackIcon /> Watch concept
      </button>
      <dialog
        className={styles.dialog}
        ref={dialog}
        aria-labelledby={title}
        onClose={() => { setRunning(false); setTime(0); }}
        onClick={event => { if (event.target === event.currentTarget) dialog.current.close(); }}
      >
        <div className={styles.player}>
          <div className={styles.caption}>
            <strong id={title}>Simulated concept</strong>
            <span>No sound</span>
            <button type="button" aria-label="Close" onClick={() => dialog.current.close()}>
              <svg aria-hidden="true" width="18" height="18" viewBox="0 0 20 20">
                <path d="M4 4l12 12M4 16L16 4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
              </svg>
            </button>
          </div>
          <Desktop time={time} step={step} playing={playing} />
          <div className={styles.controls}>
            <button
              type="button"
              aria-label={ended ? "Replay" : playing ? "Pause" : "Play"}
              onClick={() => { if (ended) setTime(0); setRunning(!playing); }}
            >
              <PlaybackIcon playing={playing} ended={ended} />
            </button>
            {steps.map(([label], i) => (
              <button
                type="button"
                key={label}
                aria-current={step === i ? "step" : undefined}
                onClick={() => { setTime(i * 50 + (playing ? 0 : 32)); setRunning(playing); }}
              >
                <span style={{"--progress": Math.max(0, Math.min(1, time / 50 - i))}} />
                {label}
              </button>
            ))}
          </div>
        </div>
      </dialog>
    </>
  );
}
