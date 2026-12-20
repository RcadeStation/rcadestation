// Text cut off with "…" (a long system name in the sidebar, a game's title on its card) slides
// slowly to its end and back while the mouse is over it or the controller has it selected, so
// the whole of it can be read. A Svelte action: <span use:marquee>. Text that fits never moves.
const SPEED = 28;          // pixels a second

let styled = false;
function style() {
  if (styled) return;
  styled = true;
  const s = document.createElement("style");
  // (rests at each end: 0-15% and 50-65% of the cycle; the slides take 35% each)
  s.textContent = `
  .rc-mq { text-overflow: clip !important; animation: rc-mq var(--mq-t) ease-in-out infinite; }
  @keyframes rc-mq {
    0%, 15% { text-indent: 0; }
    50%, 65% { text-indent: calc(-1 * var(--mq-d)); }
    100% { text-indent: 0; }
  }
  @media (prefers-reduced-motion: reduce) { .rc-mq { animation: none; } }`;
  document.head.appendChild(s);
}

export function marquee(node) {
  style();
  const host = node.closest("a, button, [tabindex]") || node;
  const start = () => {
    const over = node.scrollWidth - node.clientWidth;
    if (over <= 2) return;
    // (a slide, over / SPEED seconds, is 35% of the cycle)
    const t = Math.max(3, over / SPEED / 0.35);
    node.style.setProperty("--mq-d", `${over + 4}px`);
    node.style.setProperty("--mq-t", `${t.toFixed(2)}s`);
    node.classList.add("rc-mq");
  };
  const stop = () => node.classList.remove("rc-mq");
  const ev = [["mouseenter", start], ["mouseleave", stop], ["focusin", start], ["focusout", stop]];
  for (const [e, f] of ev) host.addEventListener(e, f);
  return { destroy() { for (const [e, f] of ev) host.removeEventListener(e, f); stop(); } };
}
