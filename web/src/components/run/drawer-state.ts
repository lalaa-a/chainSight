/**
 * Drawer state lives in the URL (`?hop=` or `?step=`), so links and Back work.
 * Native history calls update `useSearchParams` without a server round trip.
 */
let openedHere = false;

if (typeof window !== "undefined") {
  window.addEventListener("popstate", () => {
    openedHere = false;
  });
}

export type DrawerKind = "hop" | "step";

export function openDrawer(kind: DrawerKind, id: string) {
  const url = new URL(window.location.href);
  url.searchParams.delete("hop");
  url.searchParams.delete("step");
  url.searchParams.set(kind, id);
  window.history.pushState(null, "", url);
  openedHere = true;
}

/** Back out of the entry we pushed; a deep-linked drawer just drops its param. */
export function closeDrawer() {
  if (openedHere) {
    openedHere = false;
    window.history.back();
    return;
  }
  const url = new URL(window.location.href);
  url.searchParams.delete("hop");
  url.searchParams.delete("step");
  window.history.replaceState(null, "", url);
}
