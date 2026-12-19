(() => {
  const Y = "#FFCC4D", B = "#664500";
  const face = (inner) => `<circle cx="18" cy="18" r="17" fill="${Y}"/>${inner}`;
  const eyes = `<ellipse cx="12" cy="13.5" rx="2.3" ry="3.2" fill="${B}"/><ellipse cx="24" cy="13.5" rx="2.3" ry="3.2" fill="${B}"/>`;
  const shut = `<path d="M8.5 14c1.5-2.5 5-2.5 6.5 0M21 14c1.5-2.5 5-2.5 6.5 0" stroke="${B}" stroke-width="2.2" fill="none" stroke-linecap="round"/>`;
  const grin = `<path d="M8 19.5h20c0 6-4.5 9.5-10 9.5S8 25.5 8 19.5z" fill="${B}"/><path d="M10 19.5h16v3.2H10z" fill="#fff"/>`;
  const hand = (t = "") => `<g ${t}><rect x="4" y="16" width="6" height="16" rx="1.8" fill="#FFAC33"/><path d="M10 17h4.5L19 6c2.3 0 4 1.6 3.8 4.2L22 15h7.5c2.2 0 3.6 2 3 4.1l-2.4 9.6c-.5 2-2.2 3.3-4.2 3.3H13c-1.2 0-2.2-.5-3-1.2z" fill="${Y}"/></g>`;
  const palm = (x, r) => `<g transform="translate(${x} 0) rotate(${r} 18 22)"><rect x="12.5" y="11" width="11" height="21" rx="5.5" fill="${Y}" stroke="#E5A100" stroke-width="1"/><path d="M14.5 12V6.5M18 11.5V4M21.5 12V6.5" stroke="${Y}" stroke-width="3" stroke-linecap="round"/><path d="M12.5 20l-4-4" stroke="${Y}" stroke-width="3.4" stroke-linecap="round"/></g>`;
  const S = {
    smile: face(eyes + `<path d="M9 21c2.5 5.5 15.5 5.5 18 0" stroke="${B}" stroke-width="2.4" fill="none" stroke-linecap="round"/>`),
    slightly_smiling_face: face(eyes + `<path d="M11 23c3 2.5 11 2.5 14 0" stroke="${B}" stroke-width="2.2" fill="none" stroke-linecap="round"/>`),
    grin: face(eyes + grin),
    joy: face(shut + grin + `<path d="M4 15c-2 3-2 6 0 7s3.5-3 1.5-7zM32 15c2 3 2 6 0 7s-3.5-3-1.5-7z" fill="#5DADEC"/>`),
    sob: face(`<path d="M8 13h7M21 13h7" stroke="${B}" stroke-width="2.4" stroke-linecap="round"/><ellipse cx="18" cy="25" rx="6" ry="4" fill="${B}"/><path d="M9 15v18M27 15v18" stroke="#5DADEC" stroke-width="4" stroke-linecap="round"/>`),
    wink: face(`<ellipse cx="12" cy="13.5" rx="2.3" ry="3.2" fill="${B}"/><path d="M21 14c1.5-2 5-2 6.5 0" stroke="${B}" stroke-width="2.2" fill="none" stroke-linecap="round"/><path d="M10 22c3 4 13 4 16 0" stroke="${B}" stroke-width="2.4" fill="none" stroke-linecap="round"/>`),
    sweat_smile: face(shut + grin + `<path d="M28 4c-2 3-3 5-1.5 6.5S31 10 30 7z" fill="#5DADEC"/>`),
    thinking: face(`<ellipse cx="12" cy="14" rx="2.2" ry="3" fill="${B}"/><ellipse cx="24" cy="14" rx="2.2" ry="3" fill="${B}"/><path d="M8 9l6-2M22 7l5 1" stroke="${B}" stroke-width="2" stroke-linecap="round"/><path d="M13 24h9" stroke="${B}" stroke-width="2.4" stroke-linecap="round"/><path d="M9 33c0-4 3-6 6-6l6 1-2 3-4 0 2 3z" fill="#F4900C"/>`),
    sunglasses: face(`<path d="M5 12h26v2l-2 1c0 4-3 6-6 6s-4-2-5-4c-1 2-2 4-5 4s-6-2-6-6l-2-1z" fill="#292F33"/><path d="M10 24c3 3.5 13 3.5 16 0" stroke="${B}" stroke-width="2.4" fill="none" stroke-linecap="round"/>`),
    star_struck: face(`<path d="M12 9l1.6 3.4 3.6.4-2.7 2.4.8 3.6-3.3-1.9-3.3 1.9.8-3.6-2.7-2.4 3.6-.4zM24 9l1.6 3.4 3.6.4-2.7 2.4.8 3.6-3.3-1.9-3.3 1.9.8-3.6-2.7-2.4 3.6-.4z" fill="#E75A70"/>` + grin),
    party: face(eyes + `<path d="M11 23c3 3 11 3 14 0" stroke="${B}" stroke-width="2.4" fill="none" stroke-linecap="round"/><path d="M24 1l9 9-12 2z" fill="#9266CC"/><circle cx="6" cy="6" r="2" fill="#5DADEC"/><circle cx="31" cy="27" r="2" fill="#DD2E44"/>`),
    hugs: face(eyes + `<path d="M10 21c3 4 13 4 16 0" stroke="${B}" stroke-width="2.4" fill="none" stroke-linecap="round"/><circle cx="7" cy="29" r="5" fill="#FFAC33"/><circle cx="29" cy="29" r="5" fill="#FFAC33"/>`),
    heart: `<path d="M18 32S3 23 3 12.5C3 7 7 3.5 11.5 3.5c3 0 5.2 1.6 6.5 3.8 1.3-2.2 3.5-3.8 6.5-3.8C29 3.5 33 7 33 12.5 33 23 18 32 18 32z" fill="#DD2E44"/>`,
    fire: `<path d="M18 1c2 7 11 10 11 20a11 11 0 0 1-22 0c0-5.5 3-8.5 5.5-11 0 4.5 2 6.5 4 6.5-2-6.5 1.5-11.5 1.5-15.5z" fill="#F4900C"/><path d="M18 17c1.3 3.4 6 4.6 6 9a6 6 0 0 1-12 0c0-3.5 3.6-5.6 6-9z" fill="#FFCC4D"/>`,
    thumbsup: hand(),
    thumbsdown: hand('transform="rotate(180 18 18)"'),
    tada: `<path d="M3 34l7.5-22 15 15z" fill="#DD2E44"/><path d="M10.5 12l15 15" stroke="#FFAC33" stroke-width="2"/><circle cx="21" cy="6" r="2.2" fill="#5DADEC"/><circle cx="29" cy="11" r="2.2" fill="#77B255"/><circle cx="30" cy="22" r="2.2" fill="#FFCC4D"/><path d="M16 3l2 4M25 15l5-2M33 4l-4 3" stroke="#9266CC" stroke-width="2.4" stroke-linecap="round"/>`,
    white_check_mark: `<rect x="2" y="2" width="32" height="32" rx="6" fill="#77B255"/><path d="M9 18.5l6 6 12-13" stroke="#fff" stroke-width="4" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`,
    x: `<path d="M7 7l22 22M29 7L7 29" stroke="#DD2E44" stroke-width="6" stroke-linecap="round"/>`,
    eyes: `<ellipse cx="11" cy="18" rx="8" ry="12" fill="#fff" stroke="#99AAB5" stroke-width="1.5"/><ellipse cx="25" cy="18" rx="8" ry="12" fill="#fff" stroke="#99AAB5" stroke-width="1.5"/><circle cx="13" cy="20" r="4" fill="#292F33"/><circle cx="27" cy="20" r="4" fill="#292F33"/>`,
    100: `<text x="18" y="22" text-anchor="middle" font-family="DejaVu Sans" font-weight="bold" font-style="italic" font-size="15" fill="#DD2E44">100</text><path d="M5 26h26M7 30h22" stroke="#DD2E44" stroke-width="2.4" stroke-linecap="round"/>`,
    rocket: `<path d="M30 3c-9 0-16 6-19 14l8 8c8-3 14-10 14-19z" fill="#CCD6DD"/><circle cx="23" cy="13" r="3.5" fill="#55ACEE"/><path d="M11 17l-6 1 3-6 6-1zM19 25l-1 6 6-3 1-6z" fill="#DD2E44"/><path d="M9 22l-5 10 10-5z" fill="#F4900C"/>`,
    clap: palm(-5, -16) + palm(5, 16),
    pray: palm(-4, 10) + palm(4, -10),
    raised_hands: palm(-8, -14) + palm(8, 14),
    wave: palm(0, -20) + `<path d="M28 6c2 2 3 4 3 7M30 3c3 3 4 6 4 10" stroke="#5DADEC" stroke-width="2" fill="none" stroke-linecap="round"/>`,
    ok_hand: `<circle cx="13" cy="14" r="6" fill="none" stroke="${Y}" stroke-width="4"/><path d="M17 18l6-12M21 20l7-10M23 23l7-7M12 22c0 6 4 11 10 11h4" stroke="${Y}" stroke-width="4" stroke-linecap="round" fill="none"/>`,
    muscle: `<path d="M5 30c0-7 4-11 9-12l3-9c1-3 5-3 6 0l-1 7c6-1 11 2 11 8s-5 8-10 8H8c-2 0-3-1-3-2z" fill="${Y}" stroke="#E5A100"/>`,
    coffee: `<path d="M5 13h21v10c0 5-4 9-9 9h-3c-5 0-9-4-9-9z" fill="#8A4B38"/><path d="M26 16h3a4 4 0 0 1 0 8h-3" stroke="#8A4B38" stroke-width="2.4" fill="none"/><path d="M11 3c-2 3 2 4 0 7M17 3c-2 3 2 4 0 7" stroke="#99AAB5" stroke-width="2" fill="none" stroke-linecap="round"/>`,
    coffee2: `<path d="M6 14h22v9c0 5-4 9-9 9h-4c-5 0-9-4-9-9z" fill="#77B255"/><path d="M4 32h28" stroke="#5C913B" stroke-width="2.4"/>`,
    pizza: `<path d="M3 8c10-6 21-6 30 0L18 34z" fill="#FFCC4D"/><path d="M3 8c10-6 21-6 30 0l-2 3C22 6 14 6 5 11z" fill="#C1694F"/><circle cx="14" cy="15" r="3" fill="#DD2E44"/><circle cx="22" cy="18" r="3" fill="#DD2E44"/><circle cx="18" cy="25" r="2.4" fill="#DD2E44"/>`,
    birthday: `<rect x="5" y="17" width="26" height="15" rx="2" fill="#F4ABBA"/><path d="M5 22h26" stroke="#fff" stroke-width="2"/><rect x="11" y="9" width="2.6" height="8" fill="#5DADEC"/><rect x="17" y="9" width="2.6" height="8" fill="#77B255"/><rect x="23" y="9" width="2.6" height="8" fill="#FFCC4D"/><path d="M12.3 4c-1 2 1 3 0 5M18.3 4c-1 2 1 3 0 5M24.3 4c-1 2 1 3 0 5" stroke="#F4900C" stroke-width="2" fill="none"/>`,
    salad: `<path d="M3 18h30c0 8-7 14-15 14S3 26 3 18z" fill="#E1E8ED"/><circle cx="10" cy="15" r="5" fill="#77B255"/><circle cx="18" cy="13" r="5" fill="#5C913B"/><circle cx="26" cy="15" r="5" fill="#77B255"/><circle cx="15" cy="16" r="2.4" fill="#DD2E44"/>`,
    ping_pong: `<circle cx="14" cy="14" r="11" fill="#DD2E44"/><path d="M21 21l9 9" stroke="#C1694F" stroke-width="5" stroke-linecap="round"/><circle cx="30" cy="8" r="4" fill="#fff" stroke="#CCD6DD"/>`,
    sparkles: `<path d="M14 4l3 9 9 3-9 3-3 9-3-9-9-3 9-3z" fill="#FFAC33"/><path d="M28 2l1.5 4 4 1.5-4 1.5L28 13l-1.5-4-4-1.5 4-1.5z" fill="#FFCC4D"/>`,
    bulb: `<path d="M18 2a11 11 0 0 0-6 20v4h12v-4A11 11 0 0 0 18 2z" fill="#FFD983"/><rect x="12" y="27" width="12" height="6" rx="2" fill="#99AAB5"/>`,
    warning: `<path d="M18 3L2 32h32z" fill="#FFCC4D" stroke="#E5A100" stroke-width="1.5" stroke-linejoin="round"/><path d="M18 13v9" stroke="#292F33" stroke-width="3.4" stroke-linecap="round"/><circle cx="18" cy="27" r="2" fill="#292F33"/>`,
    question: `<path d="M11 11a7 7 0 1 1 10 6.3c-2 1-3 2.3-3 4.7v1" stroke="#DD2E44" stroke-width="5" fill="none" stroke-linecap="round"/><circle cx="18" cy="31" r="3" fill="#DD2E44"/>`,
    memo: `<rect x="6" y="3" width="24" height="30" rx="2" fill="#fff" stroke="#CCD6DD" stroke-width="1.5"/><path d="M11 11h14M11 16h14M11 21h10" stroke="#99AAB5" stroke-width="2" stroke-linecap="round"/><path d="M27 18l6-6 2 2-6 6-3 1z" fill="#F4900C"/>`,
    calendar: `<rect x="3" y="5" width="30" height="28" rx="3" fill="#fff" stroke="#CCD6DD" stroke-width="1.5"/><path d="M3 8a3 3 0 0 1 3-3h24a3 3 0 0 1 3 3v5H3z" fill="#DD2E44"/><text x="18" y="29" text-anchor="middle" font-family="DejaVu Sans" font-weight="bold" font-size="13" fill="#292F33">17</text>`,
  };
  window.EMOJI = (name, size = 20) => (S[name] ? `<svg class="emoji" width="${size}" height="${size}" viewBox="0 0 36 36" style="vertical-align:-${Math.round(size * 0.2)}px">${S[name]}</svg>` : `:${name}:`);
  window.EMOJI_NAMES = Object.keys(S);
  window.EMOJI_TEXT = (escaped, size = 20) => escaped.replace(/:([a-z0-9_]+):/g, (m, n) => (S[n] ? window.EMOJI(n, size) : m));
})();
