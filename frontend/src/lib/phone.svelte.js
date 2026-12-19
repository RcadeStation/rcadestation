// The phone layout's own breakpoint (the same query as the CSS in App, TopNav,
// TabBar…): narrow screens, and touch screens held on their side.
export const PHONE_QUERY = "(max-width: 860px), (max-height: 500px) and (pointer: coarse)";
const mq = matchMedia(PHONE_QUERY);
export const screen = $state({ phone: mq.matches });
mq.addEventListener("change", (e) => (screen.phone = e.matches));
