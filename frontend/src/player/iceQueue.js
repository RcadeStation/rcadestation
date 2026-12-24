// The other side's addresses (ICE candidates) can arrive before its offer or answer is set:
// the desktop app's own WebRTC sends them sooner than a browser does. A connection refuses
// them then, and with its LAN address lost, a game between two computers on one network had
// to go out through the router and back, which some routers don't do. So they're held until
// the description is set, then added.

const held = new WeakMap();   // connection -> addresses waiting (absent once it's set)

/** Add one of the other side's addresses, now or once its description is set. */
export async function addIce(pc, c) {
  if (!pc || !c) return;
  const q = held.get(pc);
  if (q || !pc.remoteDescription) {
    if (q) q.push(c); else held.set(pc, [c]);
    if (!pc.remoteDescription) return;
    return remoteSet(pc);   // (set already: an address that came in while it was being set)
  }
  try { await pc.addIceCandidate(c); } catch {}
}

/** Call right after setRemoteDescription: adds the addresses that came in early. */
export async function remoteSet(pc) {
  if (!pc) return;
  const q = held.get(pc) || [];
  held.delete(pc);
  for (const c of q) try { await pc.addIceCandidate(c); } catch {}
}
