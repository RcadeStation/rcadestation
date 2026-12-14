<script>
  // Small inline icon set (stroke icons, 24px grid).
  let { name, size = 20 } = $props();
  const P = {
    menu: "M4 7h16M4 12h16M4 17h16",
    home: "M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
    star: "m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z",
    search: "M11 4a7 7 0 1 1 0 14 7 7 0 0 1 0-14zm10 17-5-5",
    settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm7.4-3a7.4 7.4 0 0 0-.1-1.2l2-1.6-2-3.4-2.4 1a7.6 7.6 0 0 0-2-1.2L14.5 3h-5l-.4 2.6a7.6 7.6 0 0 0-2 1.2l-2.4-1-2 3.4 2 1.6a7.4 7.4 0 0 0 0 2.4l-2 1.6 2 3.4 2.4-1a7.6 7.6 0 0 0 2 1.2l.4 2.6h5l.4-2.6a7.6 7.6 0 0 0 2-1.2l2.4 1 2-3.4-2-1.6c.1-.4.1-.8.1-1.2z",
    play: "M7 4.5v15l13-7.5z",
    shuffle: "M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5",
    eye: "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zm10 3a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
    close: "M6 6l12 12M18 6 6 18",
    back: "M15 5l-7 7 7 7",
    clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-13v5l3 2",
    save: "M5 3h11l3 3v13a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2zM8 3v5h7V3M8 21v-6h8v6",
    trash: "M4 7h16M10 11v6m4-6v6M6 7l1 13h10l1-13M9 7V4h6v3",
    folder: "M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    server: "M4 4h16v6H4zm0 10h16v6H4zM8 7h.01M8 17h.01",
    chip: "M8 8h8v8H8zM4 10h2m-2 4h2m12-4h2m-2 4h2M10 4v2m4-2v2m-4 12v2m4-2v2",
    users: "M16 19v-1a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v1m7-9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm13 9v-1a4 4 0 0 0-3-3.9M16 4.1a3 3 0 0 1 0 5.8",
    pad: "M6 9h4M8 7v4m7-1h.01M18 12h.01M17 6H7a5 5 0 0 0-5 5v1a5 5 0 0 0 9 3h2a5 5 0 0 0 9-3v-1a5 5 0 0 0-5-5z",
    monitor: "M3 4h18v12H3zm5 16h8m-4-4v4",
    chart: "M4 4v16h16M8 14l4-5 3 3 5-6",
    volume: "M4 9v6h4l5 4V5L8 9zm12-1a5 5 0 0 1 0 8m3-11a9 9 0 0 1 0 14",
    mute: "M4 9v6h4l5 4V5L8 9zm11 0 5 6m0-6-5 6",
    palette: "M12 3a9 9 0 0 0 0 18c1 0 1.5-.7 1.5-1.5 0-.4-.2-.8-.4-1.1-.3-.3-.4-.6-.4-1 0-.8.7-1.5 1.5-1.5H16a5 5 0 0 0 5-5c0-4.4-4-8-9-8zM7.5 12h.01M9 7.5h.01M14 7h.01M17 10.5h.01",
    user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-8 9a8 8 0 0 1 16 0",
    refresh: "M20 11a8 8 0 0 0-14.6-4.5M4 4v4h4m-4 5a8 8 0 0 0 14.6 4.5M20 20v-4h-4",
    check: "M5 12.5l4.5 4.5L19 7",
    plus: "M12 5v14M5 12h14",
    disc: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-6a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
    restart: "M4 12a8 8 0 1 0 2.3-5.7M4 4v4h4",
    exit: "M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10",
    bolt: "M13 2 4 14h7l-1 8 9-12h-7z",
    trophy: "M8 21h8m-4-4v4M7 4h10v5a5 5 0 0 1-10 0zM7 6H4v2a3 3 0 0 0 3 3m10-5h3v2a3 3 0 0 1-3 3",
    link: "M3 7h6v10H3zM15 7h6v10h-6zM5 10h2m10 0h2M9 14c2 0 1-4 3-4s1 4 3 4",
    up: "M12 19V5m-7 7 7-7 7 7",
    help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm-2.5-11.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5V14m0 3h.01",
    grid: "M4 4h6v6H4zm10 0h6v6h-6zM4 14h6v6H4zm10 0h6v6h-6z",
    expand: "M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5",
    shrink: "M9 4v5H4m16 0h-5V4m0 16v-5h5M4 15h5v5",
    info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-10v6m0-9h.01",
    heart: "M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z",
  };
  let filled = $derived(name === "play");
</script>

<svg width={size} height={size} viewBox="0 0 24 24" fill={filled ? "currentColor" : "none"} stroke="currentColor"
  stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d={P[name] || ""} />
</svg>
