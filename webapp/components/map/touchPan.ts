import L from "leaflet";

const handled = new WeakSet<L.Map>();

// On phones the maps start with dragging off, so a one-finger swipe over a map scrolls
// the page instead of getting stuck in it. Once the user zooms in (pinch or "+"), the
// map is bigger than its box and has to be movable, so dragging turns on; zooming back
// out to the starting view turns it off again and swipes scroll the page.
export function dragWhenZoomedIn(map: L.Map | null) {
  if (!map || !L.Browser.mobile || handled.has(map)) return;
  handled.add(map);

  map.whenReady(() => {
    const startZoom = map.getZoom();
    map.on("zoomend", () => {
      if (map.getZoom() > startZoom + 0.01) map.dragging.enable();
      else map.dragging.disable();
    });
  });
}
